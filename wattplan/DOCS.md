# WattPlan

Calculates the cheapest charge and discharge schedule for a home battery, quarter-hour by quarter-hour. It only publishes a plan. It never controls anything.

## How to use it

Send prices and forecasts to `http://<hostname>:8099/plan` from an automation in Home Assistant, with the same JSON as for EMHASS. Until something does, the status is `waiting`.

The hostname is `ff109012-wattplan` when the repository was added as `https://github.com/philipplahn/wattplan-app`. With any other address, such as a copy of the repository, the first part is different. It is shown as **Hostname** on the **Info** page of WattPlan in Home Assistant. Only Home Assistant and other apps can reach this address.

The result shows up as five sensors on the device WattPlan: `sensor.wattplan_battery_power`, `sensor.wattplan_grid_power`, `sensor.wattplan_soc`, `sensor.wattplan_cost` and `sensor.wattplan_status`.

## MQTT

WattPlan gets its login from the Mosquitto app by itself. Fill in the MQTT options only if your broker runs somewhere else. Without a broker, WattPlan still answers with plans, and it keeps looking for a broker.

## Options

Each option is explained on the Configuration tab. Restart WattPlan after a change. If an option is not valid, WattPlan does not start, and the Log tab says which one it is.

## Status

- `waiting`: no plan yet since the start.
- `optimal`, `feasible`: from the last plan. `feasible` means that time ran out before the plan was proven to be the cheapest.
- `error`: the last calculation failed. The other sensors still show the last good plan.
- `stale`: no good plan for 40 minutes, or the plan has run out. The other sensors are unavailable.
