# WattPlan

Calculates the cheapest charge and discharge schedule for a home battery, quarter-hour by quarter-hour. It only publishes a plan. It never controls anything.

## How to use it

Send prices and forecasts to `http://<hostname>:8099/plan` from an automation in Home Assistant, with the same JSON as for EMHASS. If you have an electric car, see [The car](#the-car) below. Until something does, the status is `waiting`.

The hostname is `ff109012-wattplan` when the repository was added as `https://github.com/philipplahn/wattplan-app`. With any other address, such as a copy of the repository, the first part is different. It is shown as **Hostname** on the **Info** page of WattPlan in Home Assistant. Only Home Assistant and other apps can reach this address.

The result shows up as six sensors on the device WattPlan: `sensor.wattplan_battery_power`, `sensor.wattplan_grid_power`, `sensor.wattplan_soc`, `sensor.wattplan_cost`, `sensor.wattplan_ev_power` and `sensor.wattplan_status`.

## The car

WattPlan never starts or stops the car. It only says when the car should charge, and an automation of your own has to do the rest.

When a car is connected, add the object `ev` to the JSON for `/plan` and `/evaluate`. Leave it out when no car is connected.

**With `ev`, send the house without the car.** `load_power_forecast` must not contain the car's charging, and `battery_discharge_availability` must not be 0 because of the car. WattPlan adds both. If you send the car in the load too, it is counted twice. The answer has the car in `grid_w` and `cost`, and by itself in `ev_w`.

### `external`: something else decides

Use this when the charger, the car or your electricity supplier decides when to charge. WattPlan plans the battery around what the car does now, and does not guess what it will do later.

```json
"ev": {"mode": "external", "charging_now": true, "power_now_w": 7000}
```

A car that charges is expected to go on for this quarter-hour and the next three. Ask for a new plan when the car starts or stops, and send `power_now_w` when the power has settled: with 0 W, the car counts as not charging.

### `planned`: WattPlan decides when

```json
"ev": {
  "mode": "planned",
  "charging_now": false,
  "energy_needed_wh": 20000,
  "ready_by": "2027-03-01T07:00:00+01:00"
}
```

| Field | Meaning |
|---|---|
| `energy_needed_wh` | What the car must have got by `ready_by`, whatever it costs. Charged when it is cheapest |
| `energy_now_wh` | The part of `energy_needed_wh` to charge at once, whatever it costs. Default 0 |
| `energy_extra_wh` | More on top of that, only when it is cheap enough. Default 0 |
| `extra_price_limit` | Highest price per kWh for the extra energy. Needed when there is any |
| `ready_by` | When the car must be ready, with a time zone offset |

- Energies are in Wh, measured at the charger. WattPlan knows nothing about the car's battery level or target level, so work the energies out again for every request. When all are 0, the car is done.
- Solar surplus costs what it could have been sold for.
- If `ready_by` is after the last known price, only what cannot wait is planned. The rest is `ev_waiting_wh`, and extra energy always waits.
- If there is too little time, every possible quarter-hour is used and `ev_shortfall_wh` is what is missing. Extra energy that was too expensive or did not fit is `ev_skipped_wh`.

In both modes, the home battery does not discharge while the car charges. Send `"battery_may_supply": true` to allow it.

### An automation for the charger

`sensor.wattplan_ev_power` is the car's planned power now, in W. Only let it control a charger when its attribute `mode` is `planned`. In `external` mode it only shows what the car is expected to do.

| State | Meaning | What to do |
|---|---|---|
| Above 0 | Charge now | Let the car charge |
| 0 | Wait: a cheaper time is planned, or the car is done | Stop the car |
| `unavailable` or `unknown` | **WattPlan does not know** | **Let the car charge** |

**The automation must let the car charge when the sensor is unavailable.** That happens when the last plan had no `ev`, when there has been no good plan for 40 minutes, and when WattPlan is stopped or has just started. Never treat it as 0, or the car may be empty in the morning. A template such as `states('sensor.wattplan_ev_power') | float(0)` makes exactly that mistake.

**Only one system may control the charger at a time.** Before you use `planned` mode, turn off smart charging in the car, the charger and your supplier's app. If another system controls the charger, use `external`.

### What would `planned` have saved?

Send a finished charging session to `/ev/compare` to see what it cost and what `planned` mode would have made of the same energy. You can do this while something else controls the car. It never changes the sensors.

Send five lists of the same length, with one item per quarter-hour from plug-in to unplug: `ev_energy_wh` (what was charged), `load_power_forecast` (the house without the car), `pv_power_forecast`, `load_cost_forecast` and `prod_price_forecast`.

- `start` is the start of the quarter-hour when the car was plugged in: 17:30 if it was at 17:38. The lists start there too.
- `ready_by` may be left out. It is then when the car was unplugged, and a later time counts as that too.

`difference` is `actual_cost` minus `planned_cost`, so above 0 means that planning would have been cheaper. If not everything fits before `ready_by`, the missing energy is in `shortfall_wh` and is priced at the session's average.

Keep in mind:

- It uses the real prices of the whole session, also those that were not known yet at the time. So it is slightly too kind to `planned` mode.
- Rewards from your supplier or grid operator are not included. Add them to the actual side yourself.
- All energy counts as needed. It does not show what `energy_extra_wh` could save.

## MQTT

WattPlan gets its login from the Mosquitto app by itself. Fill in the MQTT options only if your broker runs somewhere else. Without a broker, WattPlan still answers with plans, and it keeps looking for a broker.

## Options

Each option is explained on the Configuration tab. Restart WattPlan after a change. If an option is not valid, WattPlan does not start, and the Log tab says which one it is.

## Status

- `waiting`: no plan yet since the start.
- `optimal`, `feasible`: from the last plan. `feasible` means that time ran out before the plan was proven to be the cheapest.
- `error`: the last calculation failed. The other sensors still show the last good plan.
- `stale`: no good plan for 40 minutes, or the plan has run out. The other sensors are unavailable.
