What's new
=======================
* Curve Speed Control and Map Data (mapd v2): ignore map curve speeds and map speed limits until GPS has a valid, accurate fix (within 30 m), preventing false low-speed slowdowns during a cold GPS start or temporary loss of fix
* Driving with Jetlink on: fixed repeated "Communication Issue Between Processes" disengages about a minute into a drive (the updater and Jetlink no longer open extra carState subscriptions that overflowed the 15-reader queue limit)
* Automatic Lane Changes (still off by default): on a new install, or when these have never been set, Minimum Lane Change Speed now starts at 35 mph (was 20 mph) and Lane Change Delay at 1.5 seconds (was 1.0 second). Values you already set are kept
* BogPilot > Vehicle Settings > Vehicle Info: new read-only Blind Spot Monitoring row that shows Yes, No or Unavailable for the car
* Jetlink without internet: if the model list (index.json) cannot be loaded, a one-time banner shows while driving, and the Settings status text and an offroad notice say so. These only appear when Jetlink is on. Driving falls back to the model already loaded on the phone. Also fixed a reset of swapped state buffers
* Calibration: when the device is moved to a different car, or Car Selection changes, the saved calibration is reset so the old car's calibration is not used. A failed car detection (MOCK) does not reset it. On a fresh calibration the first block only sets the starting point, which avoids a false "Device Remount Detected"; a fresh calibration needs about 5 seconds more of straight driving
* Reliability fixes from comma's openpilot: the camera view no longer freezes or glitches after several drives, fewer false Excessive Actuation alerts, sound alerts work on a cold boot that goes straight to driving, GPS replies no longer fall one behind, the comma 4 torque bar no longer crashes on an out-of-range value, processes no longer run catch-up frames back to back after a stall, pandad no longer uses the previous drive's safety and OBD settings when the car turns off, and a rare camera start failure is fixed
* comma 3X and comma 4: settings and completed setup are kept again after the device restarts or updates. They were being saved in temporary storage, so setup was asked again and setting changes were lost after a restart (fix tmpfs overlay on AGNOS)
* Pre-AP Model S with an MCU1 screen and a Tinkla Buddy: optional instrument cluster display. The setting Pre-AP: Tinkla Buddy Instrument Cluster (BogPilot > Vehicle Settings, shown only on Pre-AP) is off by default. When it is on, BogPilot sends the Autopilot display messages (driving state, set speed, speed limit, lane path and lead cars) on the chassis bus, so the Tinkla Buddy can show them on the instrument cluster. Display only: it never steers, accelerates or brakes. The internal panda only lets these messages through while the setting is on, and its firmware is rebuilt for this check, so the panda updates itself once on the next start. Takes effect the next time the car starts
* Tesla Model S and Model X (AP2 / AP2.5): openpilot longitudinal now works when a second panda is connected to the powertrain bus. The second panda can be a black panda (older USB panda) or an external comma panda. It is checked at startup and, only while the car is off and only when it already has a development bootloader, gets this build's panda firmware written to its app area. Its bootloader is never replaced. If the second panda cannot be used, an alert says so and the car keeps its own cruise control; steering is unchanged
* Tesla Model S (AP2 / AP2.5): the car is now also recognized as AP2 when the AP2-only frames arrive only from the Autopilot computer side, so it is no longer taken for an AP1 Model S in that case
* Tesla Model S and Model X (Pre-AP without a pedal): later starts in the same boot use the saved car details again instead of running the full car query
* Tesla AP1 Model X with openpilot longitudinal: the Gas / Brake menu now shows the Speed Limit Controller page and the standstill tap speed row, and the Tesla Tuning page now shows the Standby Brake Limit, Standby Jerk Down and Standby Jerk Up rows, as on the Model S. These rows were hidden on the Model X before; the car already used them at their default values, and no default changed. Human-Like Lane Changes is on by default on the Model X, as on the Model S (it needs the radar; a saved Off is kept)
* Tesla AP1 (Model S and Model X) with openpilot longitudinal: better lead car detection. The radar and the comma camera's view of the car ahead are combined more carefully, so a real car ahead is found sooner and held more steadily, and objects that are not a car are less often taken for one (details below)
* Tesla AP1 (Model S and Model X) and Pre-AP cruise stalk: smarter tap logic. The first tap moves the set from your current speed, later taps step as expected, and taps keep working while you press the accelerator. On the Model X these taps use the Model S stalk signals, which are not yet confirmed on a real Model X drive log, so Model X taps are provisional. (details below)
* Jetlink (comma 3X and comma 4) is now an option on every BogPilot Tesla branch. It uses the Tesla's own GPS from the car's CAN bus as the primary position source, for a faster lock and better accuracy, and to avoid the known comma 3X GPS interference when Jetlink uses its second USB-C port
* Jetlink (comma 3X and comma 4): in Experimental Mode, the jet shown when the big model is ready and openpilot is not engaged is now a warmer orange-yellow (#FFA000), so it stands out more from the other steps. Display only
* Jetlink (comma 3X and comma 4): updated to Jetlink 0.11.0. The Behavior Conditioning Model now gets the setting comma's openpilot gives it, so it drives as intended, and a big model that needs a setting Jetlink cannot give is not used, so the small model keeps driving. The comma's own download of the big model is faster, with several connections at once, and now also runs while driving and over mobile data, as Jetlink does it. The Download on cellular switch is gone. Cancel and Resume still work. Update the Jetlink app or computer to 0.11.0 too: until both are updated, the Behavior Conditioning Model does not run and the small model drives
* comma 3X and comma 4 driving screen: after the cameras restart in quick succession, the camera view no longer flashes blank. The stale display buffers are cleared and the last valid frame stays up while the view reconnects
* comma 3X driving screen: the road view now opens full width, with the left sidebar hidden, every time a drive starts and every time you come back from Settings or any other menu. Tap empty space on the road view to open the sidebar; it stays open until you tap again, or until you leave the driving view for a menu or the car turns off. The sidebar is always shown on the home screen when the car is off, and the choice is no longer saved from one drive to the next. comma 4 is unchanged
* Tesla AP1 (Model S and Model X) with openpilot longitudinal, Speed Limit Controller: when the car's map reads a higher limit than the one held (for example 55 after a 25 sign) and the camera has not read a new sign, the higher limit is now taken as soon as OpenStreetMap, from the maps downloaded on your comma, names the same limit (within 5 mph). Two independent maps agreeing is trusted, so the limit, and the speed you get when you engage, no longer stay at the last sign the camera read for minutes after you move onto a faster road, or from a slow parking area at the start of a drive. If OpenStreetMap disagrees (more than 5 mph apart) or has no data, the held limit stays, so a wrong jump on a residential street is still ignored. A lower limit is still taken at once
* Jetlink (comma 3X and comma 4): when the big model hands back to the small model while driving, openpilot no longer brakes hard for a car that is not there. For the first moments after the hand-back (at most 0.5 s), while the small model gets up to speed, openpilot keeps using the big model's last view of the road. The TAKE CONTROL alert, chime and Jetlink icon are unchanged
* Tesla AP1 (Model S and Model X) with openpilot longitudinal, Brake for Stopped Cars the Radar Sees: a stationary radar object such as a roadside sign, mailbox or post is no longer taken as a stopped car because the camera sees a moving car at about that distance. The camera has to see a stopped car there, or one clearly slower than you (18 mph or less, or under 80% of your speed), so a real stopped car is still braked for as before
* Tesla AP1 (Model S and Model X) with openpilot longitudinal, cruise stalk with the accelerator pressed: taps keep working for as long as you hold the accelerator, and your set speed is kept. An up tap never lowers the set: it keeps your set, or takes your current speed if that is higher, keeps rising with your speed while you hold the accelerator, and becomes your speed when you lift off. A down tap with the accelerator pressed still sets your current speed. While Curve Speed Control is slowing you for a curve, every tap shows your set speed for 2 s, and a later up tap keeps stepping it up (+1, or to the next multiple of 5)
* Tesla AP1 (Model S and Model X) with openpilot longitudinal, driving screen: with cruise off and no set speed, the MAX box shows - instead of 90 when no speed limit is known. Display only
* Tesla AP1 (Model S and Model X) with openpilot longitudinal: a radar object that first shows up while you are stopped, closer than 15 ft, and that the camera does not see as a car is not taken as the car ahead, so it does not keep you stopped or show the lead box. A car that was already ahead before you stopped, or one the camera sees, always counts
* Tesla AP1 (Model S and Model X) with openpilot longitudinal: a far car ahead (200 ft or more) that the camera is unsure of has to stay on the radar for half a second before it counts as the car ahead, so it does not blink on and off. A closer car, a car the camera confirms, or one you are closing on quickly (under 8 s away) counts at once, and the radar emergency braking is not affected
* Tesla Model S and Model X (AP1 and Pre-AP): the one-time Eco+ deceleration and Adaptive Accel Near Lead defaults apply on the next start on every one of these cars, including one recognized from its saved car details, and your own choice stays after that. Driving Model and map downloads start in Park
* comma 3X and comma 4 startup: while the car's power has not reached the panda yet, the comma waits for it and connects within a few seconds of power arriving, without trying to reflash it. A panda that answers but needs new firmware is still flashed at once
* comma 3X with the large model files on the device: a phone or other USB device on the USB-C cable is not taken for the external GPU accessory, so the chosen driving model loads and the comma does not wait for an accessory that is not there. A connected accessory is detected as before
* Tesla AP1 (Model S and Model X) and Pre-AP cruise stalk: the first tap while driving leaves the Speed Limit Controller. Now, while moving, the first tap up steps up from the cruise target speed (the set speed you had): a light tap up sets 1 mph above it and a deep tap up sets 5 mph above it, and the new set is never below your current speed plus the same step. The first tap down still sets your current speed: a light tap down sets 1 mph below it and a deep tap down sets the previous multiple of 5 mph below it (1 km/h and multiples of 5 km/h in metric). The new set shows on the instrument cluster and the max set speed right away, so every tap gives feedback, also while the Speed Limit Controller is holding the same speed. Later taps use the normal steps: a light tap changes the set by 1, and holding it keeps stepping by 1; a deep tap goes to the next or previous 5. If Curve Speed Control or a lead car has already slowed the car, a later down tap sets your current speed minus 1 (light) or the previous multiple of 5 below it (deep) when the normal step would still be above it, and a later up tap keeps stepping up from your set. A tap with the gas pressed keeps that speed. Down taps never go below 1 mph and up taps never go above 90 mph (145 km/h). On the Model X these taps use the Model S stalk signals, which are not yet confirmed on a real Model X drive log, so Model X taps are provisional.
* Tesla Model S and Model X (AP1 and Pre-AP) with openpilot longitudinal: the Eco+ deceleration profile is now the default on all of them, applied once when you update. Slowing for a lower set speed or speed limit is gentler (up to about 0.09 g); braking for a car ahead, a stopped car or a curve is not limited by it. You can change it in the Deceleration Profile setting and your choice then stays
* Lead car box on the driving screen (comma 3X and comma 4): the box now stays up on a stopped, creeping or very close car ahead, on the same frames the stock lead marker would show, and its speed and distance labels move above the box when it is low on the screen so they stay readable. The side speed boxes stay up through brief data gaps, can be partly cut off at the screen edges, and draw underneath the other screen elements. Display only
* Tesla AP1 (Model S and Model X) with openpilot longitudinal: openpilot can now brake harder, much sooner, for a close stopped or slow car ahead that only the radar sees. If stopping behind the car needs more than 1.2 m/s² (about 0.12 g), or you would reach it in under 3 s, the braking limit now rises to full braking (3.5 m/s², about 0.36 g) within a quarter second, and eases back once the car is no longer close. A farther car still gets the gentle 1.5 m/s² request. Once the camera agrees, normal braking applies as before. It only adds braking: it never accelerates and never goes above your set speed. Pre-AP is unchanged
* Jetlink (comma 3X and comma 4): a jet icon on the driving screen shows how far Jetlink has got (hidden while Jetlink is off). Grey: on, no link yet, or the link was lost. White: linked, the big model is getting ready. Light blue: the big model is ready, openpilot not engaged. Green with a green ring: the big model is driving, openpilot engaged. In Experimental Mode the jet is orange when the big model is ready and openpilot is not engaged, and purple inside a purple ring, the bright steering arc purple (a brighter shade of the dimmed Experimental Mode border), when the big model is driving engaged; grey and white are the same in both modes. Display only
* Tesla AP1 (Model S and Model X) with openpilot longitudinal: openpilot now brakes earlier for a stopped car ahead that the radar sees while the camera still thinks it is moving (gently, up to about 3.4 mph per second, until the camera agrees). On by default; to turn it off: Vehicle Controls, Tesla AP1: Brake for Stopped Cars the Radar Sees. It can briefly slow you for an overhead sign or a bridge. Radar Priority now also reacts to radar cars down to 4 mph (was 9 mph). Only adds braking; Pre-AP is unchanged
* Tesla AP1 (Model S and Model X) and Pre-AP, Map Curve Speed: the car no longer keeps slowing on a straight road for a map curve that is not there. If you keep driving straight for about 2 s where the map said the curve was, that curve is dropped, and a curve the map reports while you accelerate hard (it can then be over a mile away) now waits until it is at its normal distance. Braking for real curves is unchanged
* Bog to the Future: the flames now fire for a passing car going 88 mph or faster, as in the film (before, exactly 88 did not count), and they also catch a car that passes you at only a little over 88 mph when you are driving fast. After the red blind spot fill turns off, the screen now waits up to 4.0 s at 77 mph (3.4 s at 75 mph, 2.5 s at 70 mph, never more than 5 s) instead of always 2.2 s. Display only
* Jetlink (comma 3X and comma 4): after the big model drops, cancelling and engaging again now actually switches back to it. The first fraction of a second after the switch no longer counts the phone's normal catch-up as falling behind.
* Tesla AP1 (Model S and Model X) and Pre-AP: the crossed-out GPS icon now goes away as soon as the car's own GPS has a good fix, usually within a second or two of driving off, instead of waiting for the comma's GPS, which can take several minutes. Map speed limits and Map Curve Speed already use the car's position meanwhile. Other cars are unchanged
* Tesla AP1 (Model S and Model X): no more false Turn Exceeds Steering Limit warning just after you let go of the wheel. While openpilot waits for your hands to be off and eases the wheel back onto its path (up to about 1.5 s), that planned delay no longer counts as running out of steering. Steering and its limits are unchanged, and a real shortfall still warns after 1 s
* Tesla AP1 (Model S and Model X) and Pre-AP, map speed limits and Map Curve Speed: the map position now combines the comma's GPS with the car's own GPS, which has a position within a second of starting. A comma fix more than 20 m from the car's is left out, and the car's position is used until the comma has its first fix. Steering, your set speed and stalk taps are not affected. Without the car's GPS everything works as before
* Jetlink (comma 3X and comma 4): Jetlink (Off, USB computer or Android, iPhone), Jetlink early warp and the Jetlink Model pick can now be changed with the car on. A change is saved at once and takes effect after the car restarts; a note and a Reboot Now / Reboot Later question say so. Turning Jetlink on or off is refused while openpilot is engaged
* Jetlink with the car on: the big model joins the driving model when the car starts, and a switch between USB computer or Android and iPhone is made when the car is turned off, so nothing about the model that is driving changes while you drive. The menu never drops a link that is carrying the big model while engaged (switching between USB computer or Android and iPhone is still allowed); turned off while not engaged, the small model keeps driving. Reboot Now waits until you disengage. The big model never drives above the set speed
* Driving Model (comma 3X and comma 4): a pick is used from the next drive, as before, and its Download now also works in Park (and stops if the car leaves Park) instead of only with the car off. The model that is driving never changes during a drive
* comma 3X settings: the Driving Model page no longer opens with a big empty gap, so it is clear the list scrolls down to Cheddar, and the model name fits inside the - / + value. BogPilot menu rows with many buttons (Vehicle Settings, Driving Controls) make them smaller so the last one is no longer cut off. Display only
* comma 3X GPS: a fix now counts even though the comma 3X GPS does not report its accuracy, so the crossed-out GPS icon goes away once there is a fix, and map speed limits (Map Data, Mapbox) and Map Curve Speed now get the position. A GPS that reports its accuracy is judged as before
* Jetlink: the on/off switch in Developer settings is now a picker with Off, USB computer or Android, and iPhone (comma 3X and comma 4). The old switch only set USB, so an iPhone could not link; pick iPhone for an iPhone or iPad. A Wi-Fi mode set over SSH shows as Wi-Fi
* Jetlink: a read-only Big model line under the Jetlink row shows the big model and its state. With Jetlink on, BogPilot > Driving Controls > JETLINK MODEL picks the big model with - and + (after a confirm). If the computer is offline, the comma can download the model itself: car off, on Wi-Fi unless you allow cellular, keeping 6 GB free, resumable and cancellable. The early warp is on by default (Developer toggle)
* Jetlink (experimental, off by default; only tested on the comma 4, not yet on the comma 3X): a new Jetlink row in Developer settings. With a computer plugged into the comma's USB-C port, the comma can drive on the larger driving model that runs there. It joins only while openpilot is not engaged; if the link drops while engaged, the comma says TAKE CONTROL and keeps driving on the small model. The comma must be powered by the car. Jetlink is by Zeph Leggett (MIT)
* Driving screen (comma 3X and comma 4): the crossed-out GPS icon is back. It shows after 5 s with no usable GPS fix while driving, next to the screen recorder button (comma 3X) or in the lower right of the road view (comma 4). Map corner speeds for Curve Speed Control need GPS, so while it shows they may be missing or out of date: take corners with extra care. It goes away once the fix has held for 2 s. Display only
* comma 3X and comma 4, Device page: new Clear saved comma account button. It shows only when a comma connect account (email, sign-in or subscription) is saved on the device, for example on a comma that was used by someone else. Tap it and confirm, and that saved account and its cached connect data are removed. Your settings, drives and the device's own ID stay. Nothing is cleared automatically, and it does nothing on a build that has the comma cloud features
* comma 3X and comma 4: nothing goes to comma connect until you allow it. When the device is paired, a prompt with the car off names the comma account and offers Allow uploads to this account or Don't upload. Until you allow it, no drive logs, road video, boot logs or device logs go to comma, and the Connect link and live view stay off. A used comma may still be paired to its last user, so check the account. A new pairing asks again, and Uploads to comma in Device settings changes your choice. Disable Uploads still stops everything
* comma 3X and comma 4: comma connect is back as in stock openpilot 0.11.2 (registration, QR pairing, uploads, the Connect link, and a live cabin camera view with the car off). Uploads and the Connect link start only after the device is paired, and the first boot needs internet to register. Also new: an optional menu to upload sanitized rlogs from the device to BogPilot servers
* comma 3X and comma 4: BogPilot Log Upload (Developer, off by default) lets you send an error log or a drive log you pick to the BogPilot team. Personal data is removed on the device first, and it only runs with the car off and on Wi-Fi, after you link the device with an invite code from the team. It is separate from comma connect's uploads
* Tesla Pre-AP with the Comma Pedal: the pedal now counts as not responding when its sensor readings stay frozen for more than 1 s, and the panda checks the checksum and counter of every pedal frame. A pedal frame that fails the check no longer counts as a gas press, and openpilot sends no gas while the pedal is invalid
* Tesla Pre-AP with the Comma Pedal: an engage right after you let go of the accelerator no longer regens for a second or two first. The pedal starts from the level your press measured, and if your press ended within 2 s it carries on your acceleration (never more than the plan or the engage limit asks, and not at or above the set speed)
* Tesla Pre-AP with the Comma Pedal: after the 0.5 s engage ramp, acceleration stays under the same driving personality limit as the ramp (0.3 to 1.1 m/s² by speed) instead of the generic 2.0 m/s². Braking is unchanged
* Tesla AP1 and Pre-AP: when a down tap or a lower set speed leaves the car above the new set, openpilot stops asking for acceleration at once instead of easing it out over about 0.35 s. Braking still ramps in smoothly
* Tesla AP1 and Pre-AP: when a stalk pull, stalk cancel, brake or accelerator press would play the same engage or disengage sound twice within 3 s, the second one is muted. The first always plays, and the sounds of disengages and faults openpilot starts itself are never muted
* Tesla Pre-AP: Flip Radar and Radar Offset are now kept in the BogPilot settings backup with the other radar settings. Reset to Stock still leaves them alone
* Tesla Pre-AP with the Comma Pedal, Curve Speed Control: curve braking may now ask for full regen (down to your Pedal Regen Limit, -1.5 m/s² by default) when the curve needs it, instead of stopping at the 1.2 m/s² Curve Max Decel. If the curve needs more than regen can give, the Regen Limit alert asks you to brake, as for any other braking. A Curve Max Decel you set gentler is still honored. It never adds braking beyond the curve's own need or raises your set speed. AP1 is unchanged
* Pre-AP Model S, AP1 Model S and AP1 Model X: Adaptive Accel Near Lead (Gas / Brake > Longitudinal Tuning, comma 3X and comma 4) is now on by default. Close behind a slower car it eases the acceleration so the car does not surge toward it and then brake. Braking and the following distance are not changed. This update turns it on once on every one of these cars, even if you had turned it off. If you turn it off again afterwards, it stays off
* Stopped behind a car with openpilot longitudinal: the brake is no longer let go and re-applied while the car ahead's speed reading jitters. Launching from a stop now waits until the car ahead has been moving off for 0.45 s, so the car starts about 0.45 s later than before
* Tesla AP1 (Model S and Model X) with openpilot longitudinal: a car ahead in your lane, moving at 4 m/s (9 mph) or more, that the radar has followed steadily for 0.6 s and that you are closing on is now used as the lead when the camera misses it or has its distance wrong. It can only add braking, limited to 1.5 m/s² until the camera confirms it
* Tesla AP1 (Model S and Model X): while such a radar-only lead closes on you faster than 5 m/s inside 100 m, the cruise part of the plan can no longer ask for acceleration. It never adds braking itself
* Tesla AP1 (Model S and Model X) with openpilot longitudinal: a far camera-only lead is no longer dropped by the vision-only gate when a steady radar track in your lane confirms its distance
* Tesla AP1 and Pre-AP: the radar, the car events and the driver alerts do less work on the busy control cores. Blind spot flame leads are found in one pass over the radar tracks, the AP1 event rewrite and the stalk follow distance step run only when something changed, and the crash marker file is looked for once a second, not 20 times a second. The flames, leads, events, alerts and follow distances are the same as before, and the follow distance from the stalk is still saved the same moment after the ring rests.
* Tesla AP1 (Model S and Model X): the car's 'cruise control unavailable' popup and beeps no longer repeat every second while openpilot is driving in rain or with a dirty windshield. openpilot used to send a clear for the 'press accelerator to resume' prompt once a second, which also wiped the car's own camera warnings each time, so they kept popping back. The clear is now sent only while that prompt is showing
* Personality button on the screen (comma 3X and comma 4): a press or hold now reaches the car as a message, not a saved setting, so tapping it no longer writes to flash and a hold cannot stay stuck if the screen restarts. Informational alerts (follow distance, Traffic Mode, forced stop, Green Light and Lead Departed and the like) are checked 20 times a second, not 100, up to 0.04 s later, to lower CPU use. Safety and engagement alerts are not changed
* Driving screen (comma 3X and comma 4): each frame draws faster with the same picture, and the screen settings are read about once a second instead of on every frame. A brightness, screen timeout or Standby Mode change made in Settings still applies at once
* Sidebar (comma 3X): the MODELD box is removed. Tapping the CPU box now goes CPU, GPU, CPU again, and the onroad middle box goes Vehicle, CPU, GPU. GPU shows the real GPU load. If MODELD was your saved choice, the box shows CPU (or Vehicle while driving) instead
* Speed limit memory saves to the device storage at most every 60 s, was every 10 s. The newest speed limit is also kept in memory, so a restart of the planner still has it
* Curve speed learning skips rewriting its two settings-page numbers when they have not moved, and the Mapbox request count (only with a Mapbox key) saves every 60 s instead of at every request
* Tesla AP1 and Pre-AP, Map Curve Speed: when the map first reports a bend and then, as you get close, a lower speed for that same bend, the car now keeps counting down the distance to the bend instead of treating the lower speed as a new bend a full braking distance away. Before, that late lower speed could hide a bend that was only a few metres ahead, and curve braking started about 1 s later than it could. It now starts at once, within the same limits as before: it only lowers speed, never asks for more than the Curve Max Decel setting, and never goes above your set speed or a stalk tap. A much lower speed (under 75% of the old one) is still treated as a new, tighter bend
* Cellular modem: after 5 minutes with no SIM, retries slow down (2 s, 4 s, ... up to once a minute) instead of every 1.6 s, and go back to normal when a SIM is read, the modem restarts or is replugged, or the car turns on or off. A SIM put in during the slow period is picked up within a minute. Retries never stop, and nothing changes for a comma with a SIM
* Cellular modem: with no SIM in the comma, it no longer stops pppd and clears routes again on every retry (about 185 system commands a minute, each logged); it does that once, then only when it has started a connection. Retry timing is unchanged, so a SIM put in later is still picked up within about a second, and nothing changes for a comma with a SIM
* Tesla AP1 (Model S and Model X): the car process does less work on every 100 Hz step, so the busy control core has more headroom. The cluster lane and path drawing is worked out once per new driving model frame instead of on every step, and slow bookkeeping (trim detection, the dashboard speed limit freshness checks) runs less often. The CAN frames sent to the car are unchanged. Turning off Dash Cluster Integration now takes effect within a second
* Tesla AP1 and Pre-AP: after a steering pause from your hands on the wheel, steering now comes back once the wheel's hands-on level is down to 1, not only 0, as long as your torque and wheel rate stay low for 0.3 s. The pause still starts at hands-on level 2 or more. This helps in corners, where the level could sit at 1 and keep steering paused
* Tesla AP1 (Model S and Model X): a first engage of a drive is no longer cancelled right after you pull the stalk. The car can report cruise a few milliseconds before openpilot is engaged, and openpilot used to briefly ask for a cancel that could drop your engage. The stalk cancel now goes out only after openpilot has asked for it 3 frames in a row (30 ms), so a one or two frame blip is ignored. A real refusal still cancels a fraction of a second later
* BogPilot installer: a stalled download is stopped after 60 s and tried again (up to 3 times), a failed install shows the reason on the screen and returns to setup instead of freezing, and on a new or freshly flashed comma 4 the install no longer stops at 10%: if updating the stored openpilot fails, it downloads a clean copy
* Boot image: the installer sets the BogPilot boot image, so it shows from the first boot after installing. Startup still checks it on every boot. The comma 4 uses the same image, scaled by AGNOS to its screen
* comma 4: the steering arc no longer grows tall at large steering angles (at most 33 px, was 56), in proportion to the comma 3X arc. The personality and screen recorder buttons have bigger tap areas that reach the screen edge, and a tap on them no longer slides the road view over to the home screen
* Driver steering arc (comma 3X and comma 4): the blue to mint green to yellow to orange fade now runs from 120° to the 260° marker, so the yellow is spread out instead of flashing by. From 260° it still goes from orange to pink toward full lock
* Tesla AP1 and Pre-AP cruise stalk: after you tap the set above your current speed, later up taps keep stepping up from that set instead of dropping back to your current speed. If Curve Speed Control or a lead car has slowed the car since, a later tap still sets your current speed
* Tesla AP1 and Pre-AP: when openpilot slows the car because you did not respond to driver monitoring or it is disengaging, a stalk set speed can no longer hold the car at speed
* Alert sounds: with the Alert Volume Controller on, Prompt and Warning alerts never play quieter than the automatic volume, whatever their slider says. Engage, Disengage and Refuse sounds can still be set quieter
* Pre-AP with the Comma Pedal: the 'Brake if needed' regen-limit alert has its own Regen Limit Volume row in the Alert Volume Controller, so you can lower or mute its sound; the on-screen alert and red border stay.
* Forced stops: while openpilot brings the car to a forced stop, the screen counts down the distance ("Stopping in 150 ft"), then shows "Holding at a forced stop" until you press the gas pedal or Resume
* Speaker amplifier: when it fails to start, alert sounds could be silent with no warning. openpilot now tries again, and after 2 minutes shows "Audio amp power issue / Alert sounds may not play. Fully power cycle the comma." on the screen and as an offroad alert. It never blocks engaging
* Device Controls, System Settings and Utilities: a setting that did save no longer reports a failed save. The status rows read Saved, Available when parked, Not supported on this device or Couldn't save, try again
* Tesla AP1 and Pre-AP: a later drive in the same boot starts about 5 s sooner. The car's firmware list is reused when the car on the bus is the same one
* Tesla AP1 Model S and Model X: an AP1 model chosen by hand on a car with no Autopilot camera now runs dashcam only and says "AP1 selected but no Autopilot camera found / Choose Pre-AP or Auto"
* Temperature: one stuck sensor no longer makes the comma report overheating. On the AP1 Model S and Model X, a cool device with stale readings waits 60 s more before it counts as overheated, as Pre-AP already did
* Green Light and Lead Departed: the alerts now work at most stops (tiny speed noise while stopped no longer resets them), Green Light catches more drive-offs, and a shown banner stays up for at least 1 s after the car moves off
* Tesla AP1 dashboard speed limit: a map guess no longer replaces a held limit with a much higher one, and on a residential road with no held limit a map guess is capped at 30 mph (50 km/h)
* Tesla AP1 stalk hold: Experimental Mode switches during the hold itself, without waiting for the setting to save
* comma 3X sidebar: power and GPU readings come from the device status and show a dash when unknown. A stuck amplifier or power monitor can no longer hold up the device status
* Tesla AP1 with openpilot Longitudinal: no drive torque is carried into a braking plan, the release from drive into braking is smoother, and drive torque can last at most 0.12 s while openpilot asks for braking
* Tesla AP1: pressing the accelerator while engaging from a stop no longer gets one command refused by the panda
* Tesla AP1 and Pre-AP steering: how fast the wheel turns is also held to the stock lateral jerk limit, in openpilot and in the panda. At highway speed the wheel returns toward center more gently (about 20 deg/s at 55 mph instead of 40)
* Tesla AP1 (Model S and Model X) and Pre-AP steering: the wheel now turns in to a corner faster between about 5 and 65 mph, for example 44 deg/s at 34 mph and 28 deg/s at 45 mph (both were 15 deg/s), so openpilot follows corners it can take comfortably and asks you to take over less often. It stays inside the stock lateral jerk limit and the panda's limits, and turning back toward center is unchanged
* Tesla AP1 and Pre-AP: each steering session starts from the measured wheel angle, so the first steering command after a pause is no longer refused
* Tesla AP1 with openpilot longitudinal: an optional radar-only close in-lane lead, off by default, can use a moving, closing radar track when the camera has not confirmed a nearby lead. It now takes effect when turned on: before, an error on every radar update made it fall back to the normal lead choice, so it never ran. If it ever fails, the error is logged once and the normal lead choice is kept for the rest of the drive
* Panda: the unrestricted all-output debug mode is removed from the firmware. The panda is reflashed once on the next update
* comma 4: the driver camera now shows while the car is in reverse, as it does on the comma 3X, when Show Driver Camera When In Reverse is on (it is on by default). Touches are ignored while it is up, alerts still show over it, and leaving reverse returns to the road view
* comma 4: the speed pill now shows the orange curve speed slot, as on the comma 3X. When Curve Speed Control slows for a curve, the MAX spot shows the curve arrow and target speed, with "from" and your set speed when they differ, and "training" while it learns. It follows the Curve Speed Control Status Widget setting
* comma 4: Custom Log Upload Stats (Appearance, off by default) now shows on the offroad home screen, in the lower-right corner: upload rate, data and segments left, and the time left or "all sent". It needs a self-installed rsync or Nextcloud uploader

Earlier update
=======================
* Map Curve Speed: when mapd briefly stops reporting a curve, such as when it moves to the next road, openpilot keeps slowing for that curve for up to 3 s instead of letting go at once, so the car no longer speeds up into the curve and then brakes late
* Software update: the update button is greyed out and reads "available when offroad" while the car is on, on the comma 3X and the comma 4. Updates only run with the car off
* Tesla AP1 Model S and Pre-AP Model S: steering starts from a steer ratio of 14.0 (was 15.0), where it settled on real Model S drives. A ratio the car already learned is kept. The AP1 Model X stays at 16.8, and the panda steering limits are unchanged
* Settings saved in the background are never lost: a save made while another one was waiting is now always written
* Driving logs: loggerd lines up with the video encoder again when it starts a new segment ahead of it
* Fewer writes to the device storage, on the same 10 to 60 s cadence as stock openpilot:
  * Curve speed learning saves every 60 s, and only when it learned something. Its data is capped at 5,000 entries, dropping the least recently seen first
  * Tesla trim refinements and drive stats save at most every 60 s, and speed limit memory at most every 10 s
  * Pre-AP: the pedal status row reads the car's own message; the pedal heartbeat files are gone
  * The stalk Experimental Mode switch saves without holding up the car process
  * Auto Height settings save like a stock setting, off the screen thread
* Maps: downloads started while driving are limited to 5 Mbit/s, run at the lowest priority and stay off the driving cores. Automatic map updates wait until the car is off
* Tesla AP1 Model S and Model X now share the same defaults. Both use the one Disable openpilot Longitudinal Control setting, off by default, so openpilot Longitudinal with engage from a stop is on for both. The Model X also gets the rest of the Model S setup profile and the same section resets. A stock TACC choice saved on a Model X is kept. Steering values, Model X regen stop numbers and the Model X Very Low height stay car specific
* Tesla AP1 Model S with Disable openpilot Longitudinal Control on now starts in the same steering only safety mode as the Model X, so openpilot can never send speed commands while stock TACC is in use

* Pre-AP with the comma pedal: openpilot now cancels the car's own cruise control only when it is really on, so engaging no longer adds an extra stalk message that could give a single windshield wipe with the wipers in Auto
* Tesla AP1 Model S, and Model X with openpilot Longitudinal: turning the stalk follow distance ring while engaged no longer brings up a Communication Issue alert, and the driving personality on screen follows the ring right away. The new personality is saved once, 0.3 s after the ring stops

* Tesla AP1 Model X: Dash Cluster Integration works as on the Model S: lane lines, engaged state and warnings on the cluster, and openpilot's set speed with openpilot Longitudinal (stock TACC keeps its own)
* Tesla AP1 Model X with openpilot Longitudinal: engage from a stop, as on the Model S. Single pull Speed Limit Control works the same as on the Model S

* AP1 and Pre-AP Curve Speed Control: one planner slows for camera and map curves, starting earlier and easing out, with no 2 s hold and the same braking in every Deceleration Profile. Smooth Curve Braking is always on, mapd v2 and Map Curve Speed are on by default, and Curve Speed Control has its own Gas / Brake row
* Tesla AP1 Model X: blind spot monitoring works as on the Model S (border, lane fill, flames, Loud Blindspot Alert row), and lane changes wait for a clear side
* Tesla AP1 Model S and Model X: blind spot turns on once the car's blind spot signal first shows up after the car starts; until then nothing is drawn, a nudge lane change works as before and automatic lane changes are held
* Tesla AP1 Model X with air suspension: Auto Height adds Very Low for the Park and Drive heights, the lowest height the Model X touchscreen offers. The Model S keeps its four heights
* Tesla AP1 Model X with openpilot Longitudinal: the Model S throttle cut filter, set-speed shaping, stalk follow distance, stalk personality sync and Stalk Controls now work on the X, and Human-Like Lane Changes is on by default (a saved Off is kept). openpilot Longitudinal is switched on once more on the first start after updating; after that a deliberate Off sticks
* Tesla AP1 Model X: Disable openpilot Longitudinal Control is now the single longitudinal row, as on the Model S, so you can keep the car's own cruise control (stock TACC) with openpilot steering. A stock TACC choice made on the old row is kept
* Stalk follow distance: with Custom Personalities off, the stalk now uses the same stock follow times as the on-screen personality
* Drive Summary: after each drive the comma 3X home screen shows the percent of the drive with openpilot steering, the distance, the drive time and the percent in Experimental Mode; tap to close. Drive stats are now also saved when the car turns off or the device shuts down, so the end of a drive is no longer lost
* Automatic lane changes: the lane change delay completes again, so an automatic lane change starts after its delay
* New panda firmware, which updates itself on the first start after updating:
  * AP1 Model X: the Auto Height ride height request also allows Very Low, only on a Model X with Auto Height on and under the same Park and Drive rules. All other limits are unchanged
* Tesla AP1 Model S and Model X with air suspension: Auto Height replaces Lower on Park in Vehicle Controls, off by default. When you shift into Park it asks for your Park height, and when you shift from Park into Drive it asks for your Drive height. It is sent only while stopped, never while openpilot is engaged, and a height can be None. A saved Lower on Park setting carries over. Turning it on applies the next time the car starts
* Driving Model: comma.ai's Cheddar model can now be downloaded as an option in the Driving Model page while the car is off or in Park. It is checked before use and falls back to the stock model if anything is wrong; the stock model stays the Default. A model picked while driving applies on the next drive
* Sidebar: GPU now shows the real GPU load (it was stuck at its value from boot), and the sidebar slot can also show MODELD, how much of each camera frame the driving model takes: white under 80%, yellow from 80 to 100%, red over 100% or when a frame is dropped. Saved sidebar choices are kept
* Screen recorder: uses much less CPU, runs at low priority so it never competes with driving, records at half size and constant quality, and makes files about 40% smaller
* New panda firmware, which updates itself on the first start after updating:
  * AP1: the ride height request for Auto Height is allowed only while Auto Height is on, in Park, or in Drive while stopped with the accelerator released, never while moving or engaged, only for Low, Medium, High or Very High, and at most one burst per stay in Park and one per stay in Drive. All other limits are unchanged
* Maps: the map downloader starts again on the device, so a download no longer stops at "Waiting for the map downloader...". Map features that were turned off by the same fault work again
* Tesla AP1 (Model S, and Model X with openpilot Longitudinal): new experimental setting Ignore Radar Cars to the Side in Vehicle Controls, off by default. At 34 mph and up, a radar car well to the side of the car the camera sees ahead is not used as your lead, so a car in the next lane is less likely to slow you down. Turning it on applies the next time the car starts
* Tesla AP1 Model S and Model X: openpilot Longitudinal now uses a 0.35 s actuator delay (was 0.5 s), which keeps the same following and stopping gaps with smoother braking. Pre-AP stays at 0.4 s. The tuning menu help now shows each Tesla's starting values, and Actuator Delay notes that it does not apply in Experimental Mode
* Tesla AP1 and Pre-AP: new Tesla Tuning page in Vehicle Settings, shown only at the Advanced tuning level, for the acceleration ramp, comfort regen, stop shaper, curve braking and Pre-AP pedal limits. Every row starts at the car's current value, so nothing changes unless you edit it, and Reset to Tesla defaults puts them all back. It is locked while driving and applies the next time the car starts
* Driving Model: models can be downloaded from BogPilot's releases while the car is off or in Park, are checked before use, and fall back to the stock model if anything is wrong. A model picked while driving applies on the next drive
* Tesla AP1 Model X: openpilot Longitudinal is now on by default on a detected AP1 Model X. It is switched on once on the first start after updating; if you turn it off after that, it stays off. A change applies the next time the car starts, with no reboot. Engage from a stop is included, as on the Model S
* Tesla AP1 Model X: steering uses a steer ratio of 16.8 and a steering delay of 0.15 s, measured on a real Model X. With openpilot Longitudinal on, the Model S comfort defaults are on for the X too (Earlier, Gentler Regen Stops, the phantom-brake gate, Round Set Speed Tips, Curve Speed Control, Smooth Curve Braking and Map Curve Speed), and regen stops use Model X numbers
* Trim detection on AP1 and Pre-AP: single or dual motor, and Performance, are read from the car. Vehicle Options has a new Trim picker (default Auto) with a Detected line. On dual-motor cars the front motor's regen now counts in the pedal gauge and in regen stops. This changes the display and comfort braking only
* Pedal gauge: dual-motor cars show front plus rear motor power. When the motor torque reads a flat zero at high motor speed, the bars keep showing what openpilot asks for instead of going empty
* Pre-AP: a Comma Pedal that is wired but not calibrated no longer stops you from engaging. A pull engages steering only, and "Speed control off" tells you to calibrate the pedal while parked
* Pre-AP: with no Comma Pedal at car start, a pull engages steering only and the banner says "Steering only: no Comma Pedal found / Double pull for stock cruise". A Pre-AP car without a pedal is detected automatically, and can also be picked in Car Selection
* Pre-AP: re-engaging speed control with a pull brings back the last set speed of the drive, also at a stop. New setting Pre-AP: From-Stop Speed (off by default, shown when Pre AP Auto Speed is off) uses the Standstill Tap Speed at a stop instead
* AP1 steering: after a short pause in openpilot's steering commands, steering restarts cleanly instead of tripping a power steering fault, and a latched power steering code 7 (high angle rate request) now recovers without a power cycle
* New panda firmware, which updates itself on the first start after updating:
  * AP1: a steering command is allowed with power steering code 7 only while the power steering reports available and the parking brake module allows it, the same rule as code 4. All other limits are unchanged
* Show Speed Limit Offset now shows or hides the green offset badge on the speed limit sign, and is on by default. The badge text is larger and stays inside the sign. A value you saved yourself is kept
* Driver steering arc: it starts growing at 88° of wheel angle (was 120°). Colours, the 260° marker and the commanded-angle arc are unchanged
* Driving Personalities is on by default with Relaxed at 2.0 s, and a fresh install starts on Relaxed. Saved settings are kept
* AP1 and Pre-AP: Earlier, Gentler Regen Stops now adds a gentle braking layer on top of the stock braking, up to about 2 mph per second, for a slower car the radar sees. It only adds braking: following distance, emergency braking and cut-in response are unchanged
* Tesla AP1 Model X: first openpilot Longitudinal support (since replaced: it is now on by default and uses Disable openpilot Longitudinal Control, as on the Model S). The Model X wheelbase is now 2.965 m
* Driver steering arc: small and blue at first, it grows as you turn, fades through yellow to orange, then goes from orange to pink toward full lock (the 260° marker). It follows the wheel you are turning; the arc that shows what openpilot is commanding is unchanged
* Smooth Curve Braking (off by default, Gas/Brake on AP1 and Pre-AP): when Curve Speed Control slows for a curve, the braking comes as one smooth pull instead of brake, ease, brake. It only adds braking, never slows below the safe curve speed
* Custom Log Upload Stats (Appearance, off by default): on-screen upload rate and segments left for a self-installed rsync or Nextcloud uploader
* Pedal gauge: the regen bar now fills in a straight line up to 42 kW, so full regen reads close to full (38 kW fills 90 % of the bar) and 22 kW fills about half
* Maps: a download no longer stays on "Waiting for the map downloader..." until a reboot. The map downloader restarts itself if it stops, and with mapd v1 the map pieces a download missed are fetched again
* Maps: the download progress, time elapsed and time remaining rows now sit directly below Automatically Update Maps
* BogPilot > Navigation: the Maps pill now sits to the left of Navigation, on the comma 3X and the comma 4
* comma 3X sidebar: the temperature box shows °C when Metric Units is on and °F when it is off, instead of both
* comma 3X sidebar: GPU usage joins the rotation. Offroad the CPU box taps between CPU and GPU, and while driving the middle box taps through vehicle status, CPU and GPU. It shows a dash when the GPU reading is unavailable
* Navigation > Maps: pick countries or U.S. states and download their map data on the comma itself. Downloads also work while driving when the Speed Limit Controller is on; they run at low priority and resume if interrupted. Automatic updates default to Weekly and wait for unmetered Wi-Fi. On the comma 4 the region lists open as a 2-column grid of full names
* Gas/Brake, Tuning Level and Device Settings now open while driving, as in FrogPilot 0.9.7. Rows the car reads only at start ask for a reboot. Pedal calibration, the radar tests, resets and map delete or repair still need Park or the car off
* Speed Limit Offsets now start at 4 / 5 / 5 / 5 / 7 / 8 / 10 mph. An offset you saved yourself is never changed
* Screen Timeout (Onroad) now starts at 10 seconds. A saved value is kept
* Phantom braking: on AP1 and Pre-AP, a car that only the camera sees more than 164 ft ahead now needs more confidence before the car brakes for it, unless you are closing on it faster than 11 mph
* Pre-AP: a retrofitted AP1 stalk is detected automatically after you hold two different follow distances for about 2.5 s each, and remembered. Reset Hardware Settings clears it
* Pre-AP hardware tools: pedal emergency disable, Test Radar and Calibrate Radar screens, and Reset Hardware Settings, which clears only the pedal, radar, radar offset and stalk-detection settings
* Pre-AP Bosch radar retrofit: new Radar EPAS Type setting (0 to 4, default 0)
* Pre-AP: an "EPAS Not Steering" warning when the power steering stops taking steering commands, and a column angle sensor check on the steering rate
* Model X AP1 is now detected as a Model X, and an AP2 Model S is never treated as AP1
* Adaptive Accel Near Lead (off by default) for AP1 and Pre-AP
* Pedal gauge: the regen bar scale now peaks at 70 kW, so 25 kW fills 57 % of the bar instead of 70 %
* The engaged steering arc now draws the angle openpilot is commanding
* The Experimental Mode screen border is dimmer for night driving
* comma 4: Driving Personalities is listed once in Gas/Brake, and the Maps pages no longer fail to open
* Bog to the Future: lane widths are worked out once per frame, so the flames draw faster with the same picture
* Optional, off by default: Use mapd v2 (a newer map data engine) and Map Curve Speed, which slows for map curves in Speed Limit Controller
* New panda firmware, which updates itself on the first start after updating
* Holding the stalk tip in the first detent now changes the set speed by 1 every 0.2 s after a short pause, like native AP1 TACC. The deep detent still steps to the next 5. AP1 and Pre-AP with a comma pedal
* Most settings can now be changed while driving, like FrogPilot 0.9.7, including Alert Volume. Sound minimums are unchanged
  * Steering, Driving Model, Vehicle, Car Selection and Stalk Controls ask for a reboot. Disable Long applies when the car turns off or on Reboot Now, which needs you to disengage first
  * Gas/Brake, Tuning Level and resets stay locked while driving. Downloads and pedal calibration need Park or the car off
* New panda firmware, which updates itself on the first start after updating:
  * Steering commands are limited to a safe cornering force on AP1 and Pre-AP, and to ±360° of wheel angle on AP1 (Pre-AP already had that)
* Pre-AP: steering requests stay within 20° of where the wheel is
* AP1: steering recovers from a temporary power steering fault (code 4) at any speed above 0.3 m/s (about 0.7 mph), not only above about 5 mph
* A blinker that's already on when you engage no longer starts a lane change
* AP1 and Pre-AP: fewer false steering takeovers from wheel motion openpilot itself asked for
* Standstill Tap Speed shows in km/h when Metric is on. Your saved speed carries over
* Pre-AP Auto Speed (off by default): a moving double pull below the Standstill Tap Speed raises the set speed to it
* Pedal gauge: the regen bar and openpilot's accel bar now show motor power on a log scale, and the regen bar flashes light blue when openpilot asks for more regen than the motor can give
* AP1: while engaged, the cluster lane no longer ends short of a stopped car ahead, so the lead vehicle stays drawn
* Pre-AP Bosch radar retrofit: Flip Radar and Radar Offset settings (off by default)
* Pre-AP: Donor VIN entry in Vehicle Settings, and the "Steering only" banner clears after 3 s

BogPilot 0.11.2 for legacy Tesla (comma 3X, 2026-11-17)
========================
* Fixes an onroad crash on git installs. New: comma 4 UI, comma 3X sidebar Power
* Fixes the comma 3X getting stuck on the BogPilot splash screen after installing
* Rebuilt the prebuilt params library and the services built with it (pandad, camerad, loggerd, encoderd and bootlog) from the current source
* Rebuilt the panda firmware from the current safety code. The panda updates itself automatically on the first start after updating, which takes about 10 seconds
* Panda safety changes in the new firmware:
  * Pre-AP: a hard steering takeover or a power steering refusal now ends the session in the panda too, matching what the screen already showed. Pull the stalk again to re-engage
  * Pre-AP: holding the stalk through a takeover no longer re-engages. Release the stalk and pull it again
  * Pre-AP with a comma pedal: the panda reads the gas pedal only from the CAN bus it first sees the pedal on
  * Pre-AP with the Bosch radar retrofit and its toggle on (off by default): the panda now runs the radar gateway, so the radar works instead of showing radar errors
  * AP1: a temporary power steering fault (code 4) no longer locks out steering for the rest of the drive. Steering resumes only when the car reports power steering available again and allows it
  * The panda checks the Pre-AP brake message at the car's 50 Hz rate, with no visible change
  * A new panda hook reads every incoming CAN message on legacy Teslas, with no visible change by itself
* Three-bar pedal gauge showing brake, regen power, and acceleration
* Toggle for Pre-AP cars that have swapped in an iBooster
* Lead and nearby-lead boxes stay visible on the comma 3X, including under alerts
* iBooster comments in the car signal database
* Fewer false TAKE CONTROL alerts from the AP1 radar in heavy traffic
* The stock lead triangle is no longer drawn
* Settings saved under the old FrogPilot names now carry over to BogPilot on the first start after updating
* Pre-AP with the Bosch radar retrofit: the radar config is sent again if the comma starts or restarts already in Drive, and again if the radar gateway later closes. On a build before this, start in Park and let the comma fully boot before shifting

BogPilot 0.11.2 for legacy Tesla (comma 3X, 2026-11-14)
========================
* Legacy Tesla Model S / X on openpilot 0.11.2, comma 3X on AGNOS 19.9 only
* comma 3 with a Model S AP1: install bogpilot-tesla-0.9.7 instead
* Model S AP1 drive-tested; Model X AP1 and Pre-AP Model S have no engaged drive logs yet; AP2 not supported yet
* Bog to the Future, Pedals on Screen, confidence ball, blind spot lane fill and border
* Override Sensitivity, stalk hold for Experimental Mode, 0.9.7 longitudinal tuning on legacy Teslas
* Based on openpilot 0.11.2; upstream notes follow

Version 0.11.2 (2026-10-14)
=======================
* New driving model
  * Big model with 880M parameters
* Support for big models running on an external GPU
* Live stream cameras from comma connect
* Generate dashcam clips from comma connect
* Remote comma body control from comma connect
* New alert sounds
* CUPRA Born 2021-2023 support thanks to DaHansi!
* Volkswagen ID.4 2021-2025 support thanks to DaHansi!

Version 0.11.1 (2026-05-18)
========================
* New driver monitoring model
* Improved image processing pipeline for driver camera
* Improved thermal policy for comma four
* Acura MDX 2022-24 support thanks to mvl-boston!
* Rivian R1S and R1T 2025 support thanks to lukasloetkolben!

Version 0.11.0 (2026-03-17)
========================
* New driving model #36798
  * Fully trained using a learned simulator
  * Improved longitudinal performance in Experimental mode
* Reduce comma four standby power usage by 77% to 52 mW
* Kia K7 2017 support thanks to royjr!
* Lexus LS 2018 support thanks to Hacheoy!

Version 0.10.3 (2025-12-17)
========================
* New driving model #36249
  * New temporal policy architecture
  * New on-policy training physics noise model
* New driver monitoring model #36409
  * Trained on a new dataset, including comma four data
* Improved inter-process communication memory efficiency

Version 0.10.2 (2025-11-19)
========================
* comma four support

Version 0.10.1 (2025-09-08)
========================
* New driving model #36276
  * World Model: removed global localization inputs
  * World Model: 2x the number of parameters
  * World Model: trained on 4x the number of segments
  * VAE Compression Model: new architecture and training objective
  * Driving Vision Model: trained on 4x the number of segments
* New Driver Monitoring model #36198
* Acura TLX 2021 support thanks to MVL!
* Honda City 2023 support thanks to vanillagorillaa and drFritz!
* Honda N-Box 2018 support thanks to miettal!
* Honda Odyssey 2021-25 support thanks to csouers and MVL!
* Honda Passport 2026 support thanks to vanillagorillaa and MVL!

Version 0.10.0 (2025-08-05)
========================
* New driving model
  * New training architecture
     * Described in our CVPR paper: "Learning to Drive from a World Model"
     * Longitudinal MPC replaced by E2E planning from World Model in Experimental Mode
     * Action from lateral MPC as training objective replaced by E2E planning from World Model
  * Low-speed lead car ground-truth fixes
* Enable live-learned steering actuation delay
* Opt-in audio recording for dashcam video
* Acura MDX 2025 support thanks to vanillagorillaa and MVL!
* Honda Accord 2023-25 support thanks to vanillagorillaa and MVL!
* Honda CR-V 2023-25 support thanks to vanillagorillaa and MVL!
* Honda Pilot 2023-25 support thanks to vanillagorillaa and MVL!

Version 0.9.9 (2025-05-23)
========================
* New driving model
  * New training architecture using parts from MLSIM
* Steering actuation delay is now learned online
* Ford Escape 2023-24 support thanks to incognitojam!
* Ford Kuga 2024 support thanks to incognitojam!
* Hyundai Nexo 2021 support thanks to sunnyhaibin!
* Tesla Model 3 and Y support thanks to lukasloetkolben!
* Lexus RC 2023 support thanks to nelsonjchen!

Version 0.9.8 (2025-02-28)
========================
* New driving model
  * Model now gates applying positive acceleration in Chill mode
* New driver monitoring model
  * Reduced false positives related to passengers
* Image processing pipeline moved to the ISP
  * More GPU time for bigger driving models
  * Power draw reduced 0.5W, which means your device runs cooler
* Added toggle to enable driver monitoring even when openpilot is not engaged
* Localizer rewritten to remove GPS dependency at runtime
* Firehose Mode for maximizing your training data uploads
* Enable openpilot longitudinal control for Ford Q3 vehicles
* New Toyota TSS2 longitudinal tune
* Rivian R1S and R1T support thanks to lukasloetkolben!
* Ford F-150, F-150 Hybrid, Mach-E, and Ranger support

Version 0.9.7 (2024-06-13)
========================
* New driving model
  * Inputs the past curvature for smoother and more accurate lateral control
  * Simplified neural network architecture in the model's last layers
  * Minor fixes to desire augmentation and weight decay
* New driver monitoring model
  * Improved end-to-end bit for phone detection
* Adjust driving personality with the follow distance button
* Support for hybrid variants of supported Ford models
* Fingerprinting without the OBD-II port on all cars
* Improved fuzzy fingerprinting for Ford and Volkswagen

Version 0.9.6 (2024-02-27)
========================
* New driving model
  * Vision model trained on more data
  * Improved driving performance
  * Directly outputs curvature for lateral control
* New driver monitoring model
  * Trained on larger dataset
* Model path UI
  * Shows where driving model wants to be
  * Shows what model is seeing more clearly, but more jittery
* AGNOS 9
* comma body streaming and controls over WebRTC
* Improved fuzzy fingerprinting for many makes and models
* Alpha longitudinal support for new Toyota models
* Chevrolet Equinox 2019-22 support thanks to JasonJShuler and nworb-cire!
* Dodge Durango 2020-21 support
* Hyundai Staria 2023 support thanks to sunnyhaibin!
* Kia Niro Plug-in Hybrid 2022 support thanks to sunnyhaibin!
* Lexus LC 2024 support thanks to nelsonjchen!
* Toyota RAV4 2023-24 support
* Toyota RAV4 Hybrid 2023-24 support

Version 0.9.5 (2023-11-17)
========================
* New driving model
  * Improved navigate on openpilot performance using navigation instructions as an additional model input
  * Do lateral planning inside the model
  * New vision transformer architecture
* Cadillac Escalade ESV 2019 support thanks to twilsonco!
* Hyundai Azera 2022 support thanks to sunnyhaibin!
* Hyundai Azera Hybrid 2020 support thanks to chanhojung and haram-KONA!
* Hyundai Custin 2023 support thanks to sunnyhaibin and Saber422!
* Hyundai Ioniq 6 2023 support thanks to sunnyhaibin and alamo3!
* Hyundai Kona Electric 2023 (Korean version) support thanks to sunnyhaibin and haram-KONA!
* Kia K8 Hybrid (with HDA II) 2023 support thanks to sunnyhaibin!
* Kia Optima Hybrid 2019 support
* Kia Sorento Hybrid 2023 support thanks to sunnyhaibin!
* Lexus GS F 2016 support thanks to snyperifle!
* Lexus IS 2023 support thanks to L3R5!

Version 0.9.4 (2023-07-27)
========================
* comma 3X support
* Navigate on openpilot in Experimental mode
  * When navigation has a destination, openpilot will input the map information into the model, which provides useful context to help the model understand the scene
  * When navigating on openpilot, openpilot will keep left or right appropriately at forks and exits
  * When navigating on openpilot, lane change behavior is unchanged and still activated by the driver
  * When navigate on openpilot is active, the path on the map is green
* UI updates
  * Navigation settings moved to home screen and map
  * Border color always shows engagement status. Blue means disengaged, green means engaged, and grey means engaged with human overriding
  * Alerts are shown inside the border. Black means info, orange means warning, and red means critical alert
* Bookmarked segments are preserved on the device's storage
* Ford Focus 2018 support
* Kia Carnival 2023 support thanks to sunnyhaibin!

Version 0.9.3 (2023-06-29)
========================
* New driving model
  * Improved height estimation and added height tracking in liveCalibration
  * Model inputs refactor
* New driving personality setting
  * Three settings: aggressive, standard, and relaxed
  * Standard is recommended and the default
  * In aggressive mode, lead follow distance is shorter and acceleration response is quicker
  * In relaxed mode, lead follow distance is longer
* Improved fuzzy fingerprinting for Hyundai, Kia, and Genesis
* Improved thermal management logic

Version 0.9.2 (2023-05-22)
========================
* New driving model
  * Reduced turn diving
  * Trained on a new dataset
* UI updates
  * New experimental mode visualization
  * Draw MPC path instead of model-predicted path
* AGNOS 7
  * Faster boot time
  * Fixes rare no sounds bug
  * Fixes bootsplash bug at extreme temperatures
* Buick LaCrosse 2017-19 support thanks to koch-cf!
* Chevrolet Trailblazer 2021-22 support thanks to TurboCE!
* Ford Bronco Sport 2021-22 support
* Ford Escape 2020-22 support
* Ford Explorer 2020-22 support
* Ford Kuga 2020-22 support
* Ford Maverick 2022-23 support
* Genesis GV80 2023 support thanks to JWingate80!
* Honda HR-V 2023 support thanks to AlexandreSato and galegozi!
* Kia Niro EV 2023 support thanks to JosselinLecocq!
* Lexus ES 2017-18 support
* Lincoln Aviator 2021 support
* Škoda Fabia 2022-23 support thanks to jyoung8607!


Version 0.9.1 (2023-02-28)
========================
* New driving model
  * 30% improved height estimation resulting in better driving performance for tall cars
* Driver monitoring: removed timer resetting on user interaction if distracted
* UI updates
  * Adjust alert volume using ambient noise level
  * Driver monitoring icon shows driver's head pose
  * German translation thanks to Vrabetz and CzokNorris!
* Cadillac Escalade 2017 support thanks to rickygilleland!
* Chevrolet Bolt EV 2022-23 support thanks to JasonJShuler!
* Genesis GV60 2023 support thanks to sunnyhaibin!
* Hyundai Tucson 2022-23 support
* Kia K5 Hybrid 2020 support thanks to sunnyhaibin!
* Kia Niro Hybrid 2023 support thanks to sunnyhaibin!
* Kia Sorento 2022-23 support thanks to sunnyhaibin!
* Kia Sorento Plug-in Hybrid 2022 support thanks to sunnyhaibin!
* Toyota C-HR 2021 support thanks to eFiniLan!
* Toyota C-HR Hybrid 2022 support thanks to Korben00!
* Volkswagen Crafter and MAN TGE 2017-23 support thanks to jyoung8607!

Version 0.9.0 (2022-11-21)
========================
* New driving model
  * Internal feature space information content increased tenfold during training to ~700 bits, which makes the model dramatically more accurate
  * Less reliance on previous frames makes model more reactive and snappy
  * Trained in new reprojective simulator
  * Trained in 36 hours from scratch, compared to one week for previous releases
  * Training now simulates both lateral and longitudinal behavior, which allows openpilot to slow down for turns, stop at traffic lights, and more in experimental mode
* Experimental driving mode
  * End-to-end longitudinal control
  * Stops for traffic lights and stop signs
  * Slows down for turns
  * openpilot defaults to chill mode, enable experimental mode in settings
* Driver monitoring updates
  * New bigger model with added end-to-end distracted trigger
  * Reduced false positives during driver calibration
* Self-tuning torque controller: learns parameters live for each car
* Torque controller used on all Toyota, Lexus, Hyundai, Kia, and Genesis models
* UI updates
  * Matched speeds shown on car's dash
  * Multi-language in navigation
  * Improved update experience
  * Border turns grey while overriding steering
  * Bookmark events while driving; view them in comma connect
  * New onroad visualization for experimental mode
* tools: new and improved cabana thanks to deanlee!
* Experimental longitudinal support for Volkswagen, CAN-FD Hyundai, and new GM models
* Genesis GV70 2022-23 support thanks to zunichky and sunnyhaibin!
* Hyundai Santa Cruz 2021-22 support thanks to sunnyhaibin!
* Kia Sportage 2023 support thanks to sunnyhaibin!
* Kia Sportage Hybrid 2023 support thanks to sunnyhaibin!
* Kia Stinger 2022 support thanks to sunnyhaibin!

Version 0.8.16 (2022-08-26)
========================
* New driving model
  * Reduced turn cutting
* Auto-detect right hand drive setting with driver monitoring model
* Improved fan controller for comma three
* New translations
  * Japanese thanks to cydia2020!
  * Brazilian Portuguese thanks to AlexandreSato!
* Chevrolet Bolt EUV 2022-23 support thanks to JasonJShuler!
* Chevrolet Silverado 1500 2020-21 support thanks to JasonJShuler!
* GMC Sierra 1500 2020-21 support thanks to JasonJShuler!
* Hyundai Ioniq 5 2022 support thanks to sunnyhaibin!
* Hyundai Kona Electric 2022 support thanks to sunnyhaibin!
* Hyundai Tucson Hybrid 2022 support thanks to sunnyhaibin!
* Subaru Legacy 2020-22 support thanks to martinl!
* Subaru Outback 2020-22 support

Version 0.8.15 (2022-07-20)
========================
* New driving model
  * Path planning uses end-to-end output instead of lane lines at all times
  * Reduced ping pong
  * Improved lane centering
* New lateral controller based on physical wheel torque model
  * Much smoother control that's consistent across the speed range
  * Effective feedforward that uses road roll
  * Simplified tuning, all car-specific parameters can be derived from data
  * Used on select Toyota and Hyundai models at first
  * Significantly improved control on TSS-P Prius
* New driver monitoring model
  * Bigger model, covering full interior view from driver camera
  * Works with a wider variety of mounting angles
  * 3x more unique comma three training data than previous
* Navigation improvements
  * Speed limits shown while navigating
  * Faster position fix by using raw GPS measurements
* UI updates
  * Multilanguage support for settings and home screen
  * New font
  * Refreshed max speed design
  * More consistent camera view perspective across cars
* Reduced power usage: device runs cooler and fan spins less
* AGNOS 5
  * Support VSCode remote SSH target
  * Support for delta updates to reduce data usage on future OS updates
* Chrysler ECU firmware fingerprinting thanks to realfast!
* Honda Civic 2022 support
* Hyundai Tucson 2021 support thanks to bluesforte!
* Kia EV6 2022 support
* Lexus NX Hybrid 2020 support thanks to AlexandreSato!
* Ram 1500 2019-21 support thanks to realfast!

Version 0.8.14 (2022-06-01)
========================
 * New driving model
   * Bigger model, using both of comma three's road-facing cameras
   * Better at cut-in detection and tight turns
 * New driver monitoring model
   * Tweaked network structure to improve output resolution for DSP
   * Fixed bug in quantization aware training to reduce quantizing errors
   * Resulted in 7x less MSE and no more random biases at runtime
 * Added toggle to disable disengaging on the accelerator pedal
 * comma body support
 * Audi RS3 support thanks to jyoung8607!
 * Hyundai Ioniq Plug-in Hybrid 2019 support thanks to sunnyhaibin!
 * Hyundai Tucson Diesel 2019 support thanks to sunnyhaibin!
 * Toyota Alphard Hybrid 2021 support
 * Toyota Avalon Hybrid 2022 support
 * Toyota RAV4 2022 support
 * Toyota RAV4 Hybrid 2022 support

Version 0.8.13 (2022-02-18)
========================
 * Improved driver monitoring
   * Re-tuned driver pose learner for relaxed driving positions
   * Added reliance on driving model to be more scene adaptive
   * Matched strictness between comma two and comma three
 * Improved performance in turns by compensating for the road bank angle
 * Improved camera focus on the comma two
 * AGNOS 4
   * ADB support
   * improved cell auto configuration
 * NEOS 19
   * package updates
   * stability improvements
 * Subaru ECU firmware fingerprinting thanks to martinl!
 * Hyundai Santa Fe Plug-in Hybrid 2022 support thanks to sunnyhaibin!
 * Mazda CX-5 2022 support thanks to Jafaral!
 * Subaru Impreza 2020 support thanks to martinl!
 * Toyota Avalon 2022 support thanks to sshane!
 * Toyota Prius v 2017 support thanks to CT921!
 * Volkswagen Caravelle 2020 support thanks to jyoung8607!

Version 0.8.12 (2021-12-15)
========================
 * New driving model
   * Improved behavior around exits
   * Better pose accuracy at high speeds, allowing max speed of 90mph
   * Fully incorporated comma three data into all parts of training stack
 * Improved follow distance
 * Better longitudinal policy, especially in low speed traffic
 * New alert sounds
 * AGNOS 3
   * Display burn in mitigation
   * Improved audio amplifier configuration
   * System reliability improvements
   * Update Python to 3.8.10
 * Raw logs upload moved to connect.comma.ai
 * Fixed HUD alerts on newer Honda Bosch thanks to csouers!
 * Audi Q3 2020-21 support thanks to jyoung8607!
 * Lexus RC 2020 support thanks to ErichMoraga!

Version 0.8.11 (2021-11-29)
========================
 * Support for CAN FD on the red panda
 * Support for an external panda on the comma three
 * Navigation: Show more detailed instructions when approaching maneuver
 * Fixed occasional steering faults on GM cars thanks to jyoung8607!
 * Nissan ECU firmware fingerprinting thanks to robin-reckmann, martinl, and razem-io!
 * Cadillac Escalade ESV 2016 support thanks to Gibby!
 * Genesis G70 2020 support thanks to tecandrew!
 * Hyundai Santa Fe Hybrid 2022 support thanks to sunnyhaibin!
 * Mazda CX-9 2021 support thanks to Jacar!
 * Volkswagen Polo 2020 support thanks to jyoung8607!
 * Volkswagen T-Roc 2021 support thanks to jyoung8607!

Version 0.8.10 (2021-11-01)
========================
 * New driving model
   * Trained on one million minutes!!!
   * Fixed lead training making lead predictions significantly more accurate
   * Fixed several localizer dataset bugs and loss function bugs, overall improved accuracy
 * New driver monitoring model
   * Trained on latest data from both comma two and comma three
   * Increased model field of view by 40% on comma three
   * Improved model stability on masked users
   * Improved pose prediction with reworked ground-truth stack
 * Lateral and longitudinal planning MPCs now in ACADOS
 * Combined longitudinal MPCs
   * All longitudinal planning now happens in a single MPC system
   * Fixed instability in MPC problem to prevent sporadic CPU usage
 * AGNOS 2: minor stability improvements and builder repo open sourced
 * tools: new and improved replay thanks to deanlee!
 * Moved community-supported cars outside of the Community Features toggle
 * Improved FW fingerprinting reliability for Hyundai/Kia/Genesis
 * Added prerequisites for longitudinal control on Hyundai/Kia/Genesis and Honda Bosch
 * Audi S3 2015 support thanks to jyoung8607!
 * Honda Freed 2020 support thanks to belm0!
 * Hyundai Ioniq Hybrid 2020-2022 support thanks to sunnyhaibin!
 * Hyundai Santa Fe 2022 support thanks to sunnyhaibin!
 * Kia K5 2021 support thanks to sunnyhaibin!
 * Škoda Kamiq 2021 support thanks to jyoung8607!
 * Škoda Karoq 2019 support thanks to jyoung8607!
 * Volkswagen Arteon 2021 support thanks to jyoung8607!
 * Volkswagen California 2021 support thanks to jyoung8607!
 * Volkswagen Taos 2022 support thanks to jyoung8607!

Version 0.8.9 (2021-09-14)
========================
 * Improved fan control on comma three
 * AGNOS 1.5: improved stability
 * Honda e 2020 support

Version 0.8.8 (2021-08-27)
========================
 * New driving model with improved laneless performance
   * Trained on 5000+ hours of diverse driving data from 3000+ users in 40+ countries
   * Better anti-cheating methods during simulator training ensure the model hugs less when in laneless mode
   * All new desire ground-truthing stack makes the model better at lane changes
 * New driver monitoring model: improved performance on comma three
 * NEOS 18 for comma two: update packages
 * AGNOS 1.3 for comma three: fix display init at high temperatures
 * Improved auto-exposure on comma three
 * Improved longitudinal control on Honda Nidec cars
 * Hyundai Kona Hybrid 2020 support thanks to haram-KONA!
 * Hyundai Sonata Hybrid 2021 support thanks to Matt-Wash-Burn!
 * Kia Niro Hybrid 2021 support thanks to tetious!

Version 0.8.7 (2021-07-31)
========================
 * comma three support!
 * Navigation alpha for the comma three!
 * Volkswagen T-Cross 2021 support thanks to jyoung8607!

Version 0.8.6 (2021-07-21)
========================
 * Revamp lateral and longitudinal planners
   * Refactor planner output API to be more readable and verbose
   * Planners now output desired trajectories for speed, acceleration, curvature, and curvature rate
   * Use MPC for longitudinal planning when no lead car is present, makes accel and decel smoother
 * Remove "CHECK DRIVER FACE VISIBILITY" warning
 * Fixed cruise fault on some TSS2.5 Camrys and international Toyotas
 * Hyundai Elantra Hybrid 2021 support thanks to tecandrew!
 * Hyundai Ioniq PHEV 2020 support thanks to YawWashout!
 * Kia Niro Hybrid 2019 support thanks to jyoung8607!
 * Škoda Octavia RS 2016 support thanks to jyoung8607!
 * Toyota Alphard 2020 support thanks to belm0!
 * Volkswagen Golf SportWagen 2015 support thanks to jona96!
 * Volkswagen Touran 2017 support thanks to jyoung8607!

Version 0.8.5 (2021-06-11)
========================
 * NEOS update: improved reliability and stability with better voltage regulator configuration
 * Smart model-based Forward Collision Warning
 * CAN-based fingerprinting moved behind community features toggle
 * Improved longitudinal control on Toyotas with a comma pedal
 * Improved auto-brightness using road-facing camera
 * Added "Software" settings page with updater controls
 * Audi Q2 2018 support thanks to jyoung8607!
 * Hyundai Elantra 2021 support thanks to CruiseBrantley!
 * Lexus UX Hybrid 2019-2020 support thanks to brianhaugen2!
 * Toyota Avalon Hybrid 2019 support thanks to jbates9011!
 * SEAT Leon 2017 & 2020 support thanks to jyoung8607!
 * Škoda Octavia 2015 & 2019 support thanks to jyoung8607!

Version 0.8.4 (2021-05-17)
========================
 * Delay controls start until system is ready
 * Fuzzy car identification, enabled with Community Features toggle
 * Localizer optimized for increased precision and less CPU usage
 * Re-tuned lateral control to be more aggressive when model is confident
 * Toyota Mirai 2021 support
 * Lexus NX 300 2020 support thanks to goesreallyfast!
 * Volkswagen Atlas 2018-19 support thanks to jyoung8607!

Version 0.8.3 (2021-04-01)
========================
 * New model
   * Trained on new diverse dataset from 2000+ users from 30+ countries
   * Trained with improved segnet from the comma-pencil community project
   * 🥬 Dramatically improved end-to-end lateral performance 🥬
 * Toggle added to disable the use of lanelines
 * NEOS update: update packages and support for new UI
 * New offroad UI based on Qt
 * Default SSH key only used for setup
 * Kia Ceed 2019 support thanks to ZanZaD13!
 * Kia Seltos 2021 support thanks to speedking456!
 * Added support for many Volkswagen and Škoda models thanks to jyoung8607!

Version 0.8.2 (2021-02-26)
========================
 * Use model points directly in MPC (no more polyfits), making lateral planning more accurate
 * Use model heading prediction for smoother lateral control
 * Smarter actuator delay compensation
 * Improve qcamera resolution for improved video in explorer and connect
 * Adjust maximum engagement speed to better fit the model's training distribution
 * New driver monitoring model trained with 3x more diverse data
 * Improved face detection with masks
 * More predictable DM alerts when visibility is bad
 * Rewritten video streaming between openpilot processes
 * Improved longitudinal tuning on TSS2 Corolla and Rav4 thanks to briskspirit!
 * Audi A3 2015 and 2017 support thanks to keeleysam!
 * Nissan Altima 2020 support thanks to avolmensky!
 * Lexus ES Hybrid 2018 support thanks to TheInventorMan!
 * Toyota Camry Hybrid 2021 support thanks to alancyau!

Version 0.8.1 (2020-12-21)
========================
 * Original EON is deprecated, upgrade to comma two
 * Better model performance in heavy rain
 * Better lane positioning in turns
 * Fixed bug where model would cut turns on empty roads at night
 * Fixed issue where some Toyotas would not completely stop thanks to briskspirit!
 * Toyota Camry 2021 with TSS2.5 support
 * Hyundai Ioniq Electric 2020 support thanks to baldwalker!

Version 0.8.0 (2020-11-30)
========================
 * New driving model: fully 3D and improved cut-in detection
 * UI draws 2 road edges, 4 lanelines and paths in 3D
 * Major fixes to cut-in detection for openpilot longitudinal
 * Grey panda is no longer supported, upgrade to comma two or black panda
 * Lexus NX 2018 support thanks to matt12eagles!
 * Kia Niro EV 2020 support thanks to nickn17!
 * Toyota Prius 2021 support thanks to rav4kumar!
 * Improved lane positioning with uncertain lanelines, wide lanes and exits
 * Improved lateral control for Prius and Subaru

Version 0.7.10 (2020-10-29)
========================
 * Grey panda is deprecated, upgrade to comma two or black panda
 * NEOS update: update to Python 3.8.2 and lower CPU frequency
 * Improved thermals due to reduced CPU frequency
 * Update SNPE to 1.41.0
 * Reduced offroad power consumption
 * Various system stability improvements
 * Acura RDX 2020 support thanks to csouers!

Version 0.7.9 (2020-10-09)
========================
 * Improved car battery power management
 * Improved updater robustness
 * Improved realtime performance
 * Reduced UI and modeld lags
 * Increased torque on 2020 Hyundai Sonata and Palisade

Version 0.7.8 (2020-08-19)
========================
 * New driver monitoring model: improved face detection and better compatibility with sunglasses
 * Download NEOS operating system updates in the background
 * Improved updater reliability and responsiveness
 * Hyundai Kona 2020, Veloster 2019, and Genesis G70 2018 support thanks to xps-genesis!

Version 0.7.7 (2020-07-20)
========================
 * White panda is no longer supported, upgrade to comma two or black panda
 * Improved vehicle model estimation using high precision localizer
 * Improved thermal management on comma two
 * Improved autofocus for road-facing camera
 * Improved noise performance for driver-facing camera
 * Block lane change start using blindspot monitor on select Toyota, Hyundai, and Subaru
 * Fix GM ignition detection
 * Code cleanup and smaller release sizes
 * Hyundai Sonata 2020 promoted to officially supported car
 * Hyundai Ioniq Electric Limited 2019 and Ioniq SE 2020 support thanks to baldwalker!
 * Subaru Forester 2019 and Ascent 2019 support thanks to martinl!

Version 0.7.6.1 (2020-06-16)
========================
 * Hotfix: update kernel on some comma twos (orders #8570-#8680)

Version 0.7.6 (2020-06-05)
========================
 * White panda is deprecated, upgrade to comma two or black panda
 * 2017 Nissan X-Trail, 2018-19 Leaf and 2019 Rogue support thanks to avolmensky!
 * 2017 Mazda CX-5 support in dashcam mode thanks to Jafaral!
 * Huge CPU savings in modeld by using thneed!
 * Lots of code cleanup and refactors

Version 0.7.5 (2020-05-13)
========================
 * Right-Hand Drive support for both driving and driver monitoring!
 * New driving model: improved at sharp turns and lead speed estimation
 * New driver monitoring model: overall improvement on comma two
 * Driver camera preview in settings to improve mounting position
 * Added support for many Hyundai, Kia, Genesis models thanks to xx979xx!
 * Improved lateral tuning for 2020 Toyota Rav 4 (hybrid)

Version 0.7.4 (2020-03-20)
========================
 * New driving model: improved lane changes and lead car detection
 * Improved driver monitoring model: improve eye detection
 * Improved calibration stability
 * Improved lateral control on some 2019 and 2020 Toyota Prius
 * Improved lateral control on VW Golf: 20% more steering torque
 * Fixed bug where some 2017 and 2018 Toyota C-HR would use the wrong steering angle sensor
 * Support for Honda Insight thanks to theantihero!
 * Code cleanup in car abstraction layers and ui

Version 0.7.3 (2020-02-21)
========================
 * Support for 2020 Highlander thanks to che220!
 * Support for 2018 Lexus NX 300h thanks to kengggg!
 * Speed up ECU firmware query
 * Fix bug where manager would sometimes hang after shutting down the car

Version 0.7.2 (2020-02-07)
========================
 * ECU firmware version based fingerprinting for Honda & Toyota
 * New driving model: improved path prediction during turns and lane changes and better lead speed tracking
 * Improve driver monitoring under extreme lighting and add low accuracy alert
 * Support for 2019 Rav4 Hybrid thanks to illumiN8i!
 * Support for 2016, 2017 and 2020 Lexus RX thanks to illumiN8i!
 * Support for 2020 Chrysler Pacifica Hybrid thanks to adhintz!

Version 0.7.1 (2020-01-20)
========================
 * comma two support!
 * Lane Change Assist above 45 mph!
 * Replace zmq with custom messaging library, msgq!
 * Supercombo model: calibration and driving models are combined for better lead estimate
 * More robust updater thanks to jyoung8607! Requires NEOS update
 * Improve low speed ACC tuning

Version 0.7 (2019-12-13)
========================
 * Move to SCons build system!
 * Add Lane Departure Warning (LDW) for all supported vehicles!
 * NEOS update: increase wifi speed thanks to jyoung8607!
 * Adaptive driver monitoring based on scene
 * New driving model trained end-to-end: improve lane lines and lead detection
 * Smarter torque limit alerts for all cars
 * Improve GM longitudinal control: proper computations for 15Hz radar
 * Move GM port, Toyota with DSU removed, comma pedal in community features; toggle switch required
 * Remove upload over cellular toggle: only upload qlog and qcamera files if not on wifi
 * Refactor Panda code towards ISO26262 and SIL2 compliance
 * Forward stock FCW for Honda Nidec
 * Volkswagen port now standard: comma Harness intercepts stock camera

Version 0.6.6 (2019-11-05)
========================
 * Volkswagen support thanks to jyoung8607!
 * Toyota Corolla Hybrid with TSS 2.0 support thanks to u8511049!
 * Lexus ES with TSS 2.0 support thanks to energee!
 * Fix GM ignition detection and lock safety mode not required anymore
 * Log panda firmware and dongle ID thanks to martinl!
 * New driving model: improve path prediction and lead detection
 * New driver monitoring model, 4x smaller and running on DSP
 * Display an alert and don't start openpilot if panda has wrong firmware
 * Fix bug preventing EON from terminating processes after a drive
 * Remove support for Toyota giraffe without the 120Ohm resistor

Version 0.6.5 (2019-10-07)
========================
 * NEOS update: upgrade to Python3 and new installer!
 * comma Harness support!
 * New driving model: improve path prediction
 * New driver monitoring model: more accurate face and eye detection
 * Redesign offroad screen to display updates and alerts
 * Increase maximum allowed acceleration
 * Prevent car 12V battery drain by cutting off EON charge after 3 days of no drive
 * Lexus CT Hybrid support thanks to thomaspich!
 * Louder chime for critical alerts
 * Add toggle to switch to dashcam mode
 * Fix "invalid vehicle params" error on DSU-less Toyota

Version 0.6.4 (2019-09-08)
========================
 * Forward stock AEB for Honda Nidec
 * Improve lane centering on banked roads
 * Always-on forward collision warning
 * Always-on driver monitoring, except for right hand drive countries
 * Driver monitoring learns the user's normal driving position
 * Honda Fit support thanks to energee!
 * Lexus IS support

Version 0.6.3 (2019-08-12)
========================
 * Alert sounds from EON: requires NEOS update
 * Improve driver monitoring: eye tracking and improved awareness logic
 * Improve path prediction with new driving model
 * Improve lane positioning with wide lanes and exits
 * Improve lateral control on RAV4
 * Slow down for turns using model
 * Open sourced regression test to verify outputs against reference logs
 * Open sourced regression test to sanity check all car models

Version 0.6.2 (2019-07-29)
========================
 * New driving model!
 * Improve lane tracking with double lines
 * Strongly improve stationary vehicle detection
 * Strongly reduce cases of braking due to false leads
 * Better lead tracking around turns
 * Improve cut-in prediction by using neural network
 * Improve lateral control on Toyota Camry and C-HR thanks to zorrobyte!
 * Fix unintended openpilot disengagements on Jeep thanks to adhintz!
 * Fix delayed transition to offroad when car is turned off

Version 0.6.1 (2019-07-21)
========================
 * Remote SSH with comma prime and [ssh.comma.ai](https://ssh.comma.ai)
 * Panda code Misra-c2012 compliance, tested against cppcheck coverage
 * Lockout openpilot after 3 terminal alerts for driver distracted or unresponsive
 * Toyota Sienna support thanks to wocsor!

Version 0.6 (2019-07-01)
========================
 * New model, with double the pixels and ten times the temporal context!
 * Car should not take exits when in the right lane
 * openpilot uses only ~65% of the CPU (down from 75%)
 * Routes visible in connect/explorer after only 0.2% is uploaded (qlogs)
 * loggerd and sensord are open source, every line of openpilot is now open
 * Panda safety code is MISRA compliant and ships with a signed version on release2
 * New NEOS is 500MB smaller and has a reproducible usr/pipenv
 * Lexus ES Hybrid support thanks to wocsor!
 * Improve tuning for supported Toyota with TSS 2.0
 * Various other stability improvements

Version 0.5.13 (2019-05-31)
==========================
 * Reduce panda power consumption by 70%, down to 80mW, when car is off (not for GM)
 * Reduce EON power consumption by 40%, down to 1100mW, when car is off
 * Reduce CPU utilization by 20% and improve stability
 * Temporarily remove mapd functionalities to improve stability
 * Add openpilot record-only mode for unsupported cars
 * Synchronize controlsd to pandad to reduce latency
 * Remove panda support for Subaru giraffe

Version 0.5.12 (2019-05-16)
==========================
 * Improve lateral control for the Prius and Prius Prime
 * Compress logs before writing to disk
 * Remove old driving data when storage reaches 90% full
 * Fix small offset in following distance
 * Various small CPU optimizations
 * Improve offroad power consumption: require NEOS Update
 * Add default speed limits for Estonia thanks to martinl!
 * Subaru Crosstrek support thanks to martinl!
 * Toyota Avalon support thanks to njbrown09!
 * Toyota Rav4 with TSS 2.0 support thanks to wocsor!
 * Toyota Corolla with TSS 2.0 support thanks to wocsor!

Version 0.5.11 (2019-04-17)
========================
 * Add support for Subaru
 * Reduce panda power consumption by 60% when car is off
 * Fix controlsd lag every 6 minutes. This would sometimes cause disengagements
 * Fix bug in controls with new angle-offset learner in MPC
 * Reduce cpu consumption of ubloxd by rewriting it in C++
 * Improve driver monitoring model and face detection
 * Improve performance of visiond and ui
 * Honda Passport 2019 support
 * Lexus RX Hybrid 2019 support thanks to schomems!
 * Improve road selection heuristic in mapd
 * Add Lane Departure Warning to dashboard for Toyota thanks to arne182

Version 0.5.10 (2019-03-19)
========================
 * Self-tuning vehicle parameters: steering offset, tire stiffness and steering ratio
 * Improve longitudinal control at low speed when lead vehicle harshly decelerates
 * Fix panda bug going unexpectedly in DCP mode when EON is connected
 * Reduce white panda power consumption by 500mW when EON is disconnected by turning off WIFI
 * New Driver Monitoring Model
 * Support QR codes for login using comma connect
 * Refactor comma pedal FW and use CRC-8 checksum algorithm for safety. Reflashing pedal is required.
   Please see `#hw-pedal` on [discord](discord.comma.ai) for assistance updating comma pedal.
 * Additional speed limit rules for Germany thanks to arne182
 * Allow negative speed limit offsets

Version 0.5.9 (2019-02-10)
========================
 * Improve calibration using a dedicated neural network
 * Abstract planner in its own process to remove lags in controls process
 * Improve speed limits with country/region defaults by road type
 * Reduce mapd data usage with gzip thanks to eFiniLan
 * Zip log files in the background to reduce disk usage
 * Kia Optima support thanks to emmertex!
 * Buick Regal 2018 support thanks to HOYS!
 * Comma pedal support for Toyota thanks to wocsor! Note: tuning needed and not maintained by comma
 * Chrysler Pacifica and Jeep Grand Cherokee support thanks to adhintz!

Version 0.5.8 (2019-01-17)
========================
 * Open sourced visiond
 * Auto-slowdown for upcoming turns
 * Chrysler/Jeep/Fiat support thanks to adhintz!
 * Honda Civic 2019 support thanks to csouers!
 * Improve use of car display in Toyota thanks to arne182!
 * No data upload when connected to Android or iOS hotspots and "Enable Upload Over Cellular" setting is off
 * EON stops charging when 12V battery drops below 11.8V

Version 0.5.7 (2018-12-06)
========================
 * Speed limit from OpenStreetMap added to UI
 * Highlight speed limit when speed exceeds road speed limit plus a delta
 * Option to limit openpilot max speed to road speed limit plus a delta
 * Cadillac ATS support thanks to vntarasov!
 * GMC Acadia support thanks to CryptoKylan!
 * Decrease GPU power consumption
 * NEOSv8 autoupdate

Version 0.5.6 (2018-11-16)
========================
 * Refresh settings layout and add feature descriptions
 * In Honda, keep stock camera on for logging and extra stock features; new openpilot giraffe setting is 0111!
 * In Toyota, option to keep stock camera on for logging and extra stock features (e.g. AHB); 120Ohm resistor required on giraffe.
 * Improve camera calibration stability
 * More tuning to Honda positive accelerations
 * Reduce brake pump use on Hondas
 * Chevrolet Malibu support thanks to tylergets!
 * Holden Astra support thanks to AlexHill!

Version 0.5.5 (2018-10-20)
========================
 * Increase allowed Honda positive accelerations
 * Fix sporadic unexpected braking when passing semi-trucks in Toyota
 * Fix gear reading bug in Hyundai Elantra thanks to emmertex!

Version 0.5.4 (2018-09-25)
========================
 * New Driving Model
 * New Driver Monitoring Model
 * Improve longitudinal mpc in mid-low speed braking
 * Honda Accord hybrid support thanks to energee!
 * Ship mpc binaries and sensibly reduce build time
 * Calibration more stable
 * More Hyundai and Kia cars supported thanks to emmertex!
 * Various GM Volt improvements thanks to vntarasov!

Version 0.5.3 (2018-09-03)
========================
 * Hyundai Santa Fe support!
 * Honda Pilot 2019 support thanks to energee!
 * Toyota Highlander support thanks to daehahn!
 * Improve steering tuning for Honda Odyssey

Version 0.5.2 (2018-08-16)
========================
 * New calibration: more accurate, a lot faster, open source!
 * Enable orbd
 * Add little endian support to CAN packer
 * Fix fingerprint for Honda Accord 1.5T
 * Improve driver monitoring model

Version 0.5.1 (2018-08-01)
========================
 * Fix radar error on Civic sedan 2018
 * Improve thermal management logic
 * Alpha Toyota C-HR and Camry support!
 * Auto-switch Driver Monitoring to 3 min counter when inaccurate

Version 0.5 (2018-07-11)
========================
 * Driver Monitoring (beta) option in settings!
 * Make visiond, loggerd and UI use less resources
 * 60 FPS UI
 * Better car parameters for most cars
 * New sidebar with stats
 * Remove Waze and Spotify to free up system resources
 * Remove rear view mirror option
 * Calibration 3x faster

Version 0.4.7.2 (2018-06-25)
==========================
 * Fix loggerd lag issue
 * No longer prompt for updates
 * Mitigate right lane hugging for properly mounted EON (procedure on wiki)

Version 0.4.7.1 (2018-06-18)
==========================
 * Fix Acura ILX steer faults
 * Fix bug in mock car

Version 0.4.7 (2018-06-15)
==========================
 * New model!
 * GM Volt (and CT6 lateral) support!
 * Honda Bosch lateral support!
 * Improve actuator modeling to reduce lateral wobble
 * Minor refactor of car abstraction layer
 * Hack around orbd startup issue

Version 0.4.6 (2018-05-18)
==========================
 * NEOSv6 required! Will autoupdate
 * Stability improvements
 * Fix all memory leaks
 * Update C++ compiler to clang6
 * Improve front camera exposure

Version 0.4.5 (2018-04-27)
==========================
 * Release notes added to the update popup
 * Improve auto shut-off logic to disallow empty battery
 * Added onboarding instructions
 * Include orbd, the first piece of new calibration algorithm
 * Show remaining upload data instead of file numbers
 * Fix UI bugs
 * Fix memory leaks

Version 0.4.4 (2018-04-13)
==========================
 * EON are flipped! Flip your EON's mount!
 * Alpha Honda Ridgeline support thanks to energee!
 * Support optional front camera recording
 * Upload over cellular toggle now applies to all files, not just video
 * Increase acceleration when closing lead gap
 * User now prompted for future updates
 * NEO no longer supported :(

Version 0.4.3.2 (2018-03-29)
============================
 * Improve autofocus
 * Improve driving when only one lane line is detected
 * Added fingerprint for Toyota Corolla LE
 * Fixed Toyota Corolla steer error
 * Full-screen driving UI
 * Improved path drawing

Version 0.4.3.1 (2018-03-19)
============================
 * Improve autofocus
 * Add check for MPC solution error
 * Make first distracted warning visual only

Version 0.4.3 (2018-03-13)
==========================
 * Add HDR and autofocus
 * Update UI aesthetic
 * Grey panda works in Waze
 * Add alpha support for 2017 Honda Pilot
 * Slight increase in acceleration response from stop
 * Switch CAN sending to use CANPacker
 * Fix pulsing acceleration regression on Honda
 * Fix openpilot bugs when stock system is in use
 * Change starting logic for chffrplus to use battery voltage

Version 0.4.2 (2018-02-05)
==========================
 * Add alpha support for 2017 Lexus RX Hybrid
 * Add alpha support for 2018 ACURA RDX
 * Updated fingerprint to include Toyota Rav4 SE and Prius Prime
 * Bugfixes for Acura ILX and Honda Odyssey

Version 0.4.1 (2018-01-30)
==========================
 * Add alpha support for 2017 Toyota Corolla
 * Add alpha support for 2018 Honda Odyssey with Honda Sensing
 * Add alpha support for Grey Panda
 * Refactored car abstraction layer to make car ports easier
 * Increased steering torque limit on Honda CR-V by 30%

Version 0.4.0.2 (2018-01-18)
==========================
 * Add focus adjustment slider
 * Minor bugfixes

Version 0.4.0.1 (2017-12-21)
==========================
 * New UI to match chffrplus
 * Improved lateral control tuning to fix oscillations on Civic
 * Add alpha support for 2017 Toyota Rav4 Hybrid
 * Reduced CPU usage
 * Removed unnecessary utilization of fan at max speed
 * Minor bug fixes

Version 0.3.9 (2017-11-21)
==========================
 * Add alpha support for 2017 Toyota Prius
 * Improved longitudinal control using model predictive control
 * Enable Forward Collision Warning
 * Acura ILX now maintains openpilot engaged at standstill when brakes are applied

Version 0.3.8.2 (2017-10-30)
==========================
 * Add alpha support for 2017 Toyota RAV4
 * Smoother lateral control
 * Stay silent if stock system is connected through giraffe
 * Minor bug fixes

Version 0.3.7 (2017-09-30)
==========================
 * Improved lateral control using model predictive control
 * Improved lane centering
 * Improved GPS
 * Reduced tendency of path deviation near right side exits
 * Enable engagement while the accelerator pedal is pressed
 * Enable engagement while the brake pedal is pressed, when stationary and with lead vehicle within 5m
 * Disable engagement when park brake or brake hold are active
 * Fixed sporadic longitudinal pulsing in Civic
 * Cleanups to vehicle interface

Version 0.3.6.1 (2017-08-15)
============================
 * Mitigate low speed steering oscillations on some vehicles
 * Include board steering check for CR-V

Version 0.3.6 (2017-08-08)
==========================
 * Fix alpha CR-V support
 * Improved GPS
 * Fix display of target speed not always matching HUD
 * Increased acceleration after stop
 * Mitigated some vehicles driving too close to the right line

Version 0.3.5 (2017-07-30)
==========================
 * Fix bug where new devices would not begin calibration
 * Minor robustness improvements

Version 0.3.4 (2017-07-28)
==========================
 * Improved model trained on more data
 * Much improved controls tuning
 * Performance improvements
 * Bugfixes and improvements to calibration
 * Driving log can play back video
 * Acura only: system now stays engaged below 25mph as long as brakes are applied

Version 0.3.3  (2017-06-28)
===========================
 * Improved model trained on more data
 * Alpha CR-V support thanks to energee and johnnwvs!
 * Using the opendbc project for DBC files
 * Minor performance improvements
 * UI update thanks to pjlao307
 * Power off button
 * 6% more torque on the Civic

Version 0.3.2  (2017-05-22)
===========================
 * Minor stability bugfixes
 * Added metrics and rear view mirror disable to settings
 * Update model with more crowdsourced data

Version 0.3.1  (2017-05-17)
===========================
 * visiond stability bugfix
 * Add logging for angle and flashing

Version 0.3.0  (2017-05-12)
===========================
 * Add CarParams struct to improve the abstraction layer
 * Refactor visiond IPC to support multiple clients
 * Add raw GPS and beginning support for navigation
 * Improve model in visiond using crowdsourced data
 * Add improved system logging to diagnose instability
 * Rewrite baseui in React Native
 * Moved calibration to the cloud

Version 0.2.9  (2017-03-01)
===========================
 * Retain compatibility with NEOS v1

Version 0.2.8  (2017-02-27)
===========================
 * Fix bug where frames were being dropped in minute 71

Version 0.2.7  (2017-02-08)
===========================
 * Better performance and pictures at night
 * Fix ptr alignment issue in pandad
 * Fix brake error light, fix crash if too cold

Version 0.2.6  (2017-01-31)
===========================
 * Fix bug in visiond model execution

Version 0.2.5  (2017-01-30)
===========================
 * Fix race condition in manager

Version 0.2.4  (2017-01-27)
===========================
 * OnePlus 3T support
 * Enable installation as NEOS app
 * Various minor bugfixes

Version 0.2.3  (2017-01-11)
===========================
 * Reduce space usage by 80%
 * Add better logging
 * Add Travis CI

Version 0.2.2  (2017-01-10)
===========================
 * Board triggers started signal on CAN messages
 * Improved autoexposure
 * Handle out of space, improve upload status

Version 0.2.1  (2016-12-14)
===========================
 * Performance improvements, removal of more numpy
 * Fix pandad process priority
 * Make counter timer reset on use of steering wheel

Version 0.2  (2016-12-12)
=========================
 * Car/Radar abstraction layers have shipped, see openpilot/cereal/car.capnp
 * controlsd has been refactored
 * Shipped plant model and testing maneuvers
 * visiond exits more gracefully now
 * Hardware encoder in visiond should always init
 * ui now turns off the screen after 30 seconds
 * Switch to openpilot release branch for future releases
 * Added preliminary Docker container to run tests on PC

Version 0.1  (2016-11-29)
=========================
 * Initial release of openpilot
 * Adaptive cruise control is working
 * Lane keep assist is working
 * Support for Acura ILX 2016 with AcuraWatch Plus
 * Support for Honda Civic 2016 Touring Edition
