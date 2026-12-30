# Eversource NH Electric Rates for Home Assistant

Gives the Home Assistant Energy dashboard the current all-in price per kWh for
**Eversource New Hampshire, residential Rate R**. No account or API key is needed.

Rate R is a flat rate. It does not vary by hour or day: supply changes on February 1 and
August 1, and delivery usually changes on January 1, February 1, August 1 and October 1.
The integration checks once a day so that it picks up those changes.

It does not cover time-of-day rates, other Eversource states, or net-metering credits.

## Install

1. In HACS, open the three-dot menu and choose **Custom repositories**.
2. Add `https://github.com/Chedda-Development/ha-eversource-nh` with type **Integration**.
3. Download **Eversource NH Electric Rates** and restart Home Assistant.
4. Go to **Settings > Devices & services > Add integration** and search for
   **Eversource NH**.
5. Say who supplies your electricity. If your bill names a community power program or
   another supplier, enter the supply rate printed on the bill.

## Add it to the Energy dashboard

1. Go to **Settings > Dashboards > Energy** and edit your grid consumption.
2. Choose **Use an entity with current price**.
3. Select **Eversource NH Total rate** (`sensor.eversource_nh_total_rate`).

Home Assistant's currency must be set to USD. Costs are calculated from this point
forward, not for past usage. The fixed monthly customer charge is a separate sensor and is
not part of the per-kWh price.

## Sensors

| Sensor | Unit |
| --- | --- |
| Total rate (supply + delivery) | USD/kWh |
| Supply rate, Delivery rate | USD/kWh |
| Customer charge | USD/month |
| Delivery and supply rate source, Last website update | diagnostic |
| Each delivery charge (transmission, distribution and so on) | USD/kWh, disabled by default |

## Where the rates come from

1. Eversource's public [delivery][d] and [supply][s] rate pages, once a day.
2. If those cannot be read, `rates.json` in this repository.
3. Rates you enter under **Configure**, which always win.

Eversource's site refuses some automated clients. The integration identifies itself
honestly and does not try to get around a refusal. If a change date passes and no newer
rate is available, it keeps the last known price and raises a notice under
**Settings > Repairs**.

To see what happened, open the integration's three-dot menu and choose
**Download diagnostics**. `errors` lists every source that failed and why.

## Updating rates.json

Edit `custom_components/eversource_nh/rates.json` on GitHub. Installed copies pick it up
at their next daily check, with no new release.

- Set `updated` to today's date. A file with an older date is ignored.
- **Supply:** add an entry with `start`, `end` and `cents_per_kwh`.
- **Delivery:** add an entry with its `effective` date and every charge, in cents. If you
  checked and nothing changed, add the same values with the new date.

Future entries are fine and take effect at midnight on their date. Add only approved rates.

## Development

```
pip install pytest-homeassistant-custom-component
pytest
```

Not affiliated with Eversource.

[d]: https://www.eversource.com/residential/account-billing/manage-bill/about-your-bill/rates-tariffs/electric-delivery-rates/nh
[s]: https://www.eversource.com/residential/account-billing/manage-bill/about-your-bill/rates-tariffs/electric-supply-rates/nh
