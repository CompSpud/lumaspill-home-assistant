# Lumaspill for Home Assistant

Turn your TV's screen-matching lights on and off from Home Assistant.

[Lumaspill](#what-you-need) is an app for Fire TV and Android TV that matches WLED lights behind the TV to the picture. This integration adds a switch for it, and can make lamps in Home Assistant follow the picture too.

## Install

**1. Install it.** Press the button, choose **Add**, then **Install**, and restart Home Assistant.

[![Open Lumaspill in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=CompSpud&repository=lumaspill-home-assistant&category=integration)

**2. Get the TV ready.** Open Lumaspill on the TV, press down on the remote until you reach the **Home Assistant and phone** section, and turn on **Allow control**.

**3. Add your TV.** Home Assistant should find it: go to **Settings > Devices & services**, choose **Add** on Lumaspill, then **Submit**. The TV shows a code. If it matches the one in Home Assistant, choose **Allow** with the remote.

If the TV is not found, press this button and type the address shown below **Allow control**. Leave the key empty and the TV will ask you to allow it.

[![Add Lumaspill to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lumaspill)

<details>
<summary>Installing by hand</summary>

Copy `custom_components/lumaspill` into the `custom_components` folder next to your `configuration.yaml`, then restart Home Assistant and go to step 2.

</details>

## What you need

- Lumaspill running on the TV, with WLED lights already set up in it.
- Home Assistant 2026.3 or later, on the same network as the TV.
- For the install button, the Marketplace built into Home Assistant 2026.11 and later. On older versions, install [HACS](https://www.hacs.xyz/) first.

## Update

Open Lumaspill in the Marketplace, or HACS, choose **Update**, and restart Home Assistant. Your TV stays connected, so there is nothing to add again.

## Room lights

Lamps in Home Assistant can match the lights on their side of the TV. **This needs a newer Lumaspill than 1.8, which is not out yet.** Everything else here works with 1.7 and later.

1. On the TV, go to **Room lights > Add a room light > A light in Home Assistant** and choose the lamp.
2. Set **Where it is**, then choose **Test this light**.

Lights that cannot dim, hidden lights and WLED devices are left out of the list.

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
- **The TV refused the key:** reinstalling Lumaspill makes a new key. Home Assistant then asks you to connect again, or you can enter the key with **Reconfigure**, on Lumaspill's page under Devices & services.
- **The TV can only ask while Lumaspill is open:** on newer TVs, open Lumaspill on the TV, then try again.
- **The switch does nothing after a TV restart:** open Lumaspill and press Start once.
- **WLED's own light says it is off while the lights are on:** that is normal while the TV controls them. The Lumaspill switch shows the real state.

## Privacy

The integration talks only to your TV, over your own network. It has no account and no cloud.

The TV never gets a Home Assistant access token. For room lights, the integration gives it a secret webhook ID that works on your home network only. With it, the TV can list your lights by name and room, and change only the ones chosen on the TV.
