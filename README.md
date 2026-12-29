# WattPlan

WattPlan is an app for Home Assistant. It calculates the cheapest charge and discharge schedule for a home battery, quarter-hour by quarter-hour, from the electricity prices and your forecasts of load and solar production. It can also work out when an electric car should charge.

**WattPlan never controls anything.** It publishes a plan as sensors, and your own automations decide what to do with it.

## A hobby project

WattPlan is a hobby project, free for anyone to use, change and share under the MIT licence. It comes with no warranty and no promise of support or updates, and the repository may be removed at any time. If you depend on it, keep your own copy.

WattPlan only suggests a plan and never controls anything. What you do with the plan, and how your battery or charger is controlled, is your own responsibility.

## Install

You need Home Assistant OS on an amd64 machine, and an MQTT broker such as the Mosquitto app for the sensors.

1. Go to **Settings > Apps > Install app**. In the top-right menu, select **Repositories** and add `https://github.com/philipplahn/wattplan-app`.
2. Select **WattPlan**, then **Install**.
3. On the **Configuration** tab, set the options for your battery (`battery_capacity_wh`, `max_discharge_w`, `wear_cost_per_kwh`) and your grid connection (`max_import_w`, `max_export_w`, `inverter_max_w`). The default values are only examples.
4. Select **Start**.

Any currency works, as long as every price uses the same one. Nothing is converted: the option `currency` only sets the unit of `sensor.wattplan_cost`.

The defaults for `wear_cost_per_kwh`, `ev_keep_charging_margin` and `reserve_shortfall_cost` suit SEK. With EUR, set them to about a tenth, or the battery will hardly be used.

## Send data

WattPlan makes a plan when something sends it data. Add this to `configuration.yaml` and restart Home Assistant:

```yaml
rest_command:
  wattplan_plan:
    url: http://ff109012-wattplan:8099/plan
    method: post
    content_type: application/json
    timeout: 30
    payload: "{{ payload | to_json }}"
```

Then call `rest_command.wattplan_plan` from an automation every 15 minutes, with the data itself as `payload` (`"{{ my_data }}"`, without `to_json`). It looks like this:

```json
{
  "prediction_horizon": 96,
  "soc_init": 0.55,
  "soc_final": 0.20,
  "battery_minimum_state_of_charge": 0.10,
  "battery_charge_power_max": 8000,
  "load_power_forecast": [600, 550, ...],
  "pv_power_forecast": [0, 0, ...],
  "load_cost_forecast": [1.45, 1.40, ...],
  "prod_price_forecast": [0.60, 0.55, ...],
  "battery_discharge_availability": [1, 1, ...]
}
```

- Every list has `prediction_horizon` values (8 to 144), one per quarter-hour. The first one is for the quarter-hour we are in now.
- Powers are in W, prices in your currency per kWh and battery levels from 0 to 1.
- `load_cost_forecast` is what you pay with everything included, and `prod_price_forecast` is what you get for what you sell.
- `soc_final` is the lowest battery level at the end of the plan.
- `battery_discharge_availability` is 0 where the battery must not discharge, otherwise 1.

If you have an electric car, add the object `ev`. See [the documentation](wattplan/DOCS.md#the-car).

## Read the result

| Sensor | Shows |
|---|---|
| `sensor.wattplan_battery_power` | Planned battery power now, in W |
| `sensor.wattplan_grid_power` | Planned grid power now, in W. Positive when you buy |
| `sensor.wattplan_soc` | Planned battery level at the end of this quarter-hour, in % |
| `sensor.wattplan_cost` | Cost of the whole plan, in your currency |
| `sensor.wattplan_ev_power` | Planned car power now, in W |
| `sensor.wattplan_status` | `optimal` when all is well |

| `sensor.wattplan_battery_power` | Meaning |
|---|---|
| Positive, and `grid_power` is 0 or positive | Cover the house from the battery. Use self-consumption, so that the battery follows the real load |
| Positive, and `grid_power` is negative | Discharge at this power, and sell what the house does not use |
| Negative | Charge the battery |
| 0 | Rest |
| `unavailable` | There is no current plan |

The sensors move to the next quarter-hour by themselves. Most have the whole plan in the attribute `plan`.

## Act on it

These are starting points. Test them while you watch.

### Battery

Every inverter is different, so `script.my_inverter` is a placeholder for a script of your own. It gets a `mode`, which is one of `automatic`, `self_consumption`, `discharge`, `charge` or `rest`, and a `power` in W, which only matters for `charge` and `discharge`. `automatic` means that the inverter decides for itself, as it does without WattPlan. The delay is there because the sensors arrive one after another.

```yaml
alias: Battery follows WattPlan
mode: queued
triggers:
  - trigger: state
    entity_id:
      - sensor.wattplan_battery_power
      - sensor.wattplan_grid_power
    to: null
actions:
  - delay: "00:00:01"
  - action: script.my_inverter
    data:
      mode: >
        {% set power = states('sensor.wattplan_battery_power') %}
        {% set grid = states('sensor.wattplan_grid_power') | float(0) %}
        {% if not is_number(power) %}automatic
        {% elif power | float > 0 and grid >= -100 %}self_consumption
        {% elif power | float > 0 %}discharge
        {% elif power | float < 0 %}charge
        {% else %}rest{% endif %}
      power: "{{ states('sensor.wattplan_battery_power') | float(0) | abs }}"
```

### Car

Use this only if you send `ev` with `mode` set to `planned`, and nothing else controls the charger. The car charges when the sensor is unavailable, because WattPlan then does not know. 0 means wait. The sensor moves to the next quarter-hour before the new plan arrives, so waiting a minute avoids stopping and starting the car for nothing.

```yaml
alias: Car follows WattPlan
mode: queued
triggers:
  - trigger: state
    entity_id: sensor.wattplan_ev_power
    to: null
    for: "00:01:00"
actions:
  - choose:
      - conditions:
          - condition: state
            entity_id: sensor.wattplan_ev_power
            state: [unavailable, unknown]
        sequence:
          - action: switch.turn_on
            target:
              entity_id: switch.my_car_charger
      - conditions:
          - condition: state
            entity_id: sensor.wattplan_ev_power
            attribute: mode
            state: planned
        sequence:
          - action: "switch.turn_{{ 'on' if states('sensor.wattplan_ev_power') | float > 0 else 'off' }}"
            target:
              entity_id: switch.my_car_charger
```

## More

[The documentation](wattplan/DOCS.md) has all fields for the car, how to follow the sun, MQTT and what each status means. Every option is explained on the **Configuration** tab in Home Assistant.
