# Lumaspill for Home Assistant

Turn your TV's screen-matching lights on and off from Home Assistant.

[Lumaspill](#what-you-need) is an app for Fire TV and Android TV that matches WLED lights behind the TV to the picture. This integration adds a switch for it.

## Install

**1. Install it.** Press the button, choose **Add**, then **Install**, and restart Home Assistant.

[![Open Lumaspill in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=CompSpud&repository=lumaspill-home-assistant&category=integration)

**2. Add your TV.**

[![Add Lumaspill to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lumaspill)

It asks for an address and a key. Both are on the TV:

1. Open Lumaspill on the TV.
2. Press down on the remote until you reach the **Home Assistant and phone** section.
3. Turn on **Allow control**. The address and key appear just below it.

<details>
<summary>Installing by hand</summary>

Copy `custom_components/lumaspill` into the `custom_components` folder next to your `configuration.yaml`, then restart Home Assistant and go to step 2.

</details>

## What you need

- Lumaspill running on the TV, with WLED lights already set up in it.
- Home Assistant 2026.3 or later, on the same network as the TV.
- For the install button, the Marketplace built into Home Assistant 2026.11 and later. On older versions, install [HACS](https://www.hacs.xyz/) first.

## Dashboard card

This card shows whether the lights are matching the picture, and tapping it turns that on or off. The **Colour** button opens WLED's own brightness, colour wheel and effects. It needs [Bubble Card](https://github.com/Clooos/Bubble-Card) and Home Assistant's own WLED integration.

On your dashboard, choose Edit > Add card > Manual and paste:

```yaml
type: custom:bubble-card
card_type: button
button_type: switch
entity: switch.lumaspill # your Lumaspill switch
name: TV lights
icon: mdi:television-ambient-light
show_state: true
tap_action:
  action: more-info
button_action:
  tap_action:
    action: toggle
sub_button:
  - entity: light.wled # your WLED light
    name: Colour
    icon: mdi:palette
    show_name: true
    tap_action:
      action: more-info
```

Change the two entity names to yours. If you chose a room for the TV, the switch has the room first, as in `switch.bedroom_lumaspill`.

While the TV lights are on, the picture replaces WLED's own colour. Turn them off to use the colour you set in WLED.

## If it does not work

- **The TV did not answer:** check that the TV is on, Allow control is on, and the address matches. Reserving the TV's address in your router stops it changing.
- **The TV refused the key:** reinstalling Lumaspill makes a new key. Enter it with Reconfigure, on Lumaspill's page under Devices & services.
- **The switch does nothing after a TV restart:** open Lumaspill and press Start once.
- **WLED's own light says it is off while the lights are on:** that is normal while the TV controls them. The Lumaspill switch shows the real state.

## Privacy

The integration talks only to your TV, over your own network. It has no account and no cloud.
