#include <libusb-1.0/libusb.h>

#include <cstring>
#include <iterator>
#include <stdexcept>

#include "common/swaglog.h"
#include "selfdrive/pandad/panda_comms.h"


// Same VID/PID pairs as panda/python (0x3801 is comma's registered VID)
static bool is_panda_usb(const libusb_device_descriptor &desc) {
  const bool vid_ok = (desc.idVendor == 0xbbaa) || (desc.idVendor == 0x3801);
  const bool pid_ok = (desc.idProduct == 0xddee) || (desc.idProduct == 0xddcc);
  return vid_ok && pid_ok;
}

static libusb_context *init_usb_ctx() {
  libusb_context *context = nullptr;
  if (libusb_init(&context) != 0) {
    LOGE("libusb initialization error");
    return nullptr;
  }
#if LIBUSB_API_VERSION >= 0x01000106
  libusb_set_option(context, LIBUSB_OPTION_LOG_LEVEL, LIBUSB_LOG_LEVEL_INFO);
#else
  libusb_set_debug(context, 3);
#endif
  return context;
}

// The panda serial is 24 hex characters, the same as the SPI link reports
static std::string read_serial(libusb_device_handle *handle, const libusb_device_descriptor &desc) {
  unsigned char desc_serial[32] = {0};
  int ret = libusb_get_string_descriptor_ascii(handle, desc.iSerialNumber, desc_serial, std::size(desc_serial));
  if (ret < 0) {
    return "";
  }
  return std::string((char *)desc_serial, ret);
}

std::vector<std::string> PandaUsbHandle::list() {
  std::vector<std::string> serials;
  libusb_context *context = init_usb_ctx();
  if (context == nullptr) {
    return serials;
  }

  libusb_device **dev_list = nullptr;
  ssize_t num_devices = libusb_get_device_list(context, &dev_list);
  if (num_devices < 0) {
    LOGE("libusb can't get device list");
  } else {
    for (ssize_t i = 0; i < num_devices; ++i) {
      libusb_device_descriptor desc;
      if (libusb_get_device_descriptor(dev_list[i], &desc) != 0 || !is_panda_usb(desc)) {
        continue;
      }
      libusb_device_handle *handle = nullptr;
      if (libusb_open(dev_list[i], &handle) != 0 || handle == nullptr) {
        continue;
      }
      std::string serial = read_serial(handle, desc);
      libusb_close(handle);
      if (serial.size() == 24) {
        serials.push_back(serial);
      }
    }
  }

  if (dev_list != nullptr) {
    libusb_free_device_list(dev_list, 1);
  }
  libusb_exit(context);
  return serials;
}

PandaUsbHandle::PandaUsbHandle(std::string serial) {
  try {
    if (serial.empty()) {
      throw std::runtime_error("Error connecting to panda: a USB panda is opened by serial only");
    }

    ctx = init_usb_ctx();
    if (ctx == nullptr) {
      throw std::runtime_error("Error connecting to panda: libusb init failed");
    }

    libusb_device **dev_list = nullptr;
    ssize_t num_devices = libusb_get_device_list(ctx, &dev_list);
    if (num_devices < 0) {
      throw std::runtime_error("Error connecting to panda: can't get USB device list");
    }

    for (ssize_t i = 0; i < num_devices && dev_handle == nullptr; ++i) {
      libusb_device_descriptor desc;
      if (libusb_get_device_descriptor(dev_list[i], &desc) != 0 || !is_panda_usb(desc)) {
        continue;
      }
      libusb_device_handle *handle = nullptr;
      if (libusb_open(dev_list[i], &handle) != 0 || handle == nullptr) {
        continue;
      }
      if (read_serial(handle, desc) == serial) {
        dev_handle = handle;
      } else {
        libusb_close(handle);
      }
    }
    libusb_free_device_list(dev_list, 1);

    if (dev_handle == nullptr) {
      throw std::runtime_error("Error connecting to panda: USB serial not found");
    }
    hw_serial = serial;

    if (libusb_kernel_driver_active(dev_handle, 0) == 1) {
      libusb_detach_kernel_driver(dev_handle, 0);
    }
    if (libusb_set_configuration(dev_handle, 1) != 0) {
      throw std::runtime_error("Error connecting to panda: USB set configuration failed");
    }
    if (libusb_claim_interface(dev_handle, 0) != 0) {
      throw std::runtime_error("Error connecting to panda: USB claim interface failed");
    }
  } catch (...) {
    cleanup();
    throw;
  }
}

PandaUsbHandle::~PandaUsbHandle() {
  cleanup();
}

void PandaUsbHandle::cleanup() {
  if (dev_handle != nullptr) {
    libusb_release_interface(dev_handle, 0);
    libusb_close(dev_handle);
    dev_handle = nullptr;
  }
  if (ctx != nullptr) {
    libusb_exit(ctx);
    ctx = nullptr;
  }
}

void PandaUsbHandle::handle_usb_issue(int err, const char func[]) {
  LOGE_100("usb error %d \"%s\" in %s", err, libusb_strerror((enum libusb_error)err), func);
  if (err == LIBUSB_ERROR_NO_DEVICE) {
    LOGE("lost connection");
    connected = false;
    comms_healthy = false;
  }
}

// A control request that never completes would stall pandad, so TIMEOUT (0, wait forever) means this long here
static const unsigned int USB_CONTROL_TIMEOUT_MS = 500;
// The main loop runs at 100 Hz, so a read on a quiet bus gives up quickly; a timeout is not an error
static const unsigned int USB_BULK_READ_TIMEOUT_MS = 2;
static const int USB_RETRIES = 3;

int PandaUsbHandle::control_write(uint8_t request, uint16_t param1, uint16_t param2, unsigned int timeout) {
  if (!connected || dev_handle == nullptr) {
    return LIBUSB_ERROR_NO_DEVICE;
  }
  const uint8_t type = LIBUSB_ENDPOINT_OUT | LIBUSB_REQUEST_TYPE_VENDOR | LIBUSB_RECIPIENT_DEVICE;
  int err = 0;
  for (int attempt = 0; attempt < USB_RETRIES && connected; ++attempt) {
    err = libusb_control_transfer(dev_handle, type, request, param1, param2, nullptr, 0, timeout == 0 ? USB_CONTROL_TIMEOUT_MS : timeout);
    if (err >= 0) {
      break;
    }
    handle_usb_issue(err, __func__);
  }
  if (err < 0) {
    comms_healthy = false;
  }
  return err;
}

int PandaUsbHandle::control_read(uint8_t request, uint16_t param1, uint16_t param2, unsigned char *data, uint16_t length, unsigned int timeout) {
  if (!connected || dev_handle == nullptr) {
    return LIBUSB_ERROR_NO_DEVICE;
  }
  const uint8_t type = LIBUSB_ENDPOINT_IN | LIBUSB_REQUEST_TYPE_VENDOR | LIBUSB_RECIPIENT_DEVICE;
  int err = 0;
  for (int attempt = 0; attempt < USB_RETRIES && connected; ++attempt) {
    err = libusb_control_transfer(dev_handle, type, request, param1, param2, data, length, timeout == 0 ? USB_CONTROL_TIMEOUT_MS : timeout);
    if (err >= 0) {
      break;
    }
    handle_usb_issue(err, __func__);
  }
  if (err < 0) {
    comms_healthy = false;
  }
  return err;
}

int PandaUsbHandle::bulk_write(unsigned char endpoint, unsigned char* data, int length, unsigned int timeout) {
  if (!connected || dev_handle == nullptr) {
    return 0;
  }
  int transferred = 0;
  int err = libusb_bulk_transfer(dev_handle, endpoint, data, length, &transferred, timeout == 0 ? USB_CONTROL_TIMEOUT_MS : timeout);
  if (err == LIBUSB_ERROR_TIMEOUT) {
    LOGW("Transmit buffer full");
  } else if (err != 0 || length != transferred) {
    handle_usb_issue(err, __func__);
  }
  return transferred;
}

int PandaUsbHandle::bulk_read(unsigned char endpoint, unsigned char* data, int length, unsigned int timeout) {
  if (!connected || dev_handle == nullptr) {
    return 0;
  }
  int transferred = 0;
  int err = libusb_bulk_transfer(dev_handle, endpoint, data, length, &transferred, timeout == 0 ? USB_BULK_READ_TIMEOUT_MS : timeout);
  if (err == LIBUSB_ERROR_OVERFLOW) {
    comms_healthy = false;
    LOGE_100("overflow got 0x%x", transferred);
  } else if (err != 0 && err != LIBUSB_ERROR_TIMEOUT) {
    handle_usb_issue(err, __func__);
  }
  return transferred;
}
