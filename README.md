# SupplyLens Freight Emissions

**Shipment-level greenhouse gas accounting for a US shipper's freight: how much each shipment emitted, how good
the data behind that figure is, which lanes and carriers drive the total, and what the options to cut it cost.**

**[Try the live dashboard](https://supplylens-freight-emissions.streamlit.app)** — runs in your browser on simulated data, nothing to install.

![The Freight Emissions dashboard overview, running on the simulated sample data](docs/dashboard.jpg)

For every shipment the calculation is the common activity-based one: weight times distance gives tonne-km, and
tonne-km times an emission factor for the mode (truckload, LTL, intermodal rail, air, ocean, parcel) gives kg
of CO2e, adjusted for load factor and empty running where they are known. Around that it keeps two things in
view:

1. **How much rests on what.** Every shipment carries a data-quality grade (reported weight and distance, an
   estimated distance, a filled-in weight, a table default) and a low/high range, so each total says how much
   of it is measured and how much is assumed.
2. **What to do about it.** Hotspots by lane, carrier and customer; what-ifs for mode shift, LTL consolidation
   and fuller trucks, each with the emissions saved next to the change in freight cost and transit time; and
   progress against a reduction target.

The included shipments are simulated and the carriers and customers are invented. Results on them show that the
method works and how its errors behave; they are not findings about real freight. The built-in emission factors
are illustrative placeholders, not the published values of any agency, standard or reporting programme: replace
them with the factors of the programme you report under. The output is an estimate, not a certified or audited
emissions inventory.

## What it does

| Question | Where | Function |
|---|---|---|
| How much did the freight emit, and between what bounds? | **Overview** | `calculate_emissions`, `totals`, `headline` |
| How do the modes compare in total and per tonne-km? | **Overview** | `summarise` |
| Is intensity on course for a reduction target? | **Overview** | `target_progress`, `target_sentence` |
| Which lanes, carriers and customers drive the total? | **Hotspots** | `hotspots` |
| How good is the data behind each figure, and how much rests on defaults? | **Shipments & data quality** | `data_quality`, `defaults_share` |
| How was this one shipment calculated? | **Shipments & data quality** | `explain_shipment` |
| What would mode shift, consolidation or fuller trucks save, and what do they cost in dollars and days? | **What-if scenarios** | `mode_shift`, `consolidate_ltl`, `improve_load_factor`, `compare` |
| How far can the estimate be from the truth? | **Method & limits** | `evaluate.accuracy`, `evaluate.coverage`, `evaluate.seed_check` |

Outputs: shipment-level results and summary tables as CSV, a single-file HTML report, and a command line for
all of it.

## Results on the simulated data

One simulated year, January to December 2025: 4,000 shipments on 65 lanes, from four distribution centres and
three port cities to 34 customers, with 14 carriers. 1,416 are LTL, 1,259 truckload, 913 parcel, 173 ocean, 155
air and 84 intermodal. The records have gaps on purpose: 482 shipments have no weight, 2,100 have no distance
(several carriers report none), 638 go to three places that are not in the built-in metro table, and 1,075 of
the truckloads carry a load factor.

The estimate: 29.8 million tonne-km and **1,698 t CO2e (range 1,211 to 2,398)**, or 57 g per tonne-km.

| Mode | Shipments | t CO2e | Low to high | Share | g per tonne-km | On defaults |
|---|---|---|---|---|---|---|
| Truckload | 1,259 | 1,203 | 902 to 1,617 | 70.9% | 71.2 | 7% |
| LTL | 1,416 | 226 | 148 to 342 | 13.3% | 120.0 | 25% |
| Ocean | 173 | 117 | 63 to 206 | 6.9% | 15.0 | 4% |
| Intermodal rail | 84 | 78 | 49 to 123 | 4.6% | 25.0 | 20% |
| Air | 155 | 69 | 46 to 102 | 4.1% | 800.0 | 10% |
| Parcel | 913 | 4 | 2 to 8 | 0.3% | 350.0 | 45% |

"On defaults" is the share of the mode's emissions from shipments with a filled-in weight or a default
distance. The intensities are the placeholder factors; truckload differs from its 70 because reported load
factors and empty running adjust it.

- **Data quality.** 64% of emissions come from shipments with a reported weight and distance (grade A), 27%
  have an estimated distance (B), 5% a filled-in weight (C) and 5% a table default (D). Parcel is the worst
  recorded mode and matters least; 13% of truckload emissions were calculated without a reported load factor.
- **Hotspots.** Ten of the 65 lanes account for 57% of emissions and eight reach half. The third largest,
  Columbus to Fargo (8.0%), has 19% of its emissions on defaults, because Fargo is not in the metro table.
  Three truckload carriers account for 57%.
- **Mode shift.** 352 truckload shipments on 22 lanes run 1,200 km or more. Moving half of them to intermodal
  saves 194 t CO2e (70 to 326 across the factor ranges), 11.5% of the total. The freight cost on those
  shipments falls by $56,423 and transit goes from 2.9 to 4.9 days, both of which follow from the assumptions
  (10% cheaper, two days slower), not from the data.
- **LTL consolidation.** With a seven-day window and at least half a truck, 22 pools of 107 LTL shipments
  qualify: 11 t saved (-1 to 24), 0.6% of the total, for $35,223 less freight cost and 1.2 days more transit
  on average. A small lever on this base; a 14-day window raises it to 25 t and adds four days.
- **Fuller trucks.** If the 738 truckloads under 75% full had moved in trucks 75% full: 185 t saved (145 to
  238), 10.9% of the total, and 25% less truck cost on that freight, for an assumed day of waiting.
- **Target.** Intensity fell from 61.8 g per tonne-km in the first quarter to 54.3 in the last (-12.0%), because
  the simulation moves some long-haul truckload to rail and uses less air as the year goes on. The last
  quarter is already below a 10% target (55.6), and a straight line through the twelve months stays below it.

**How far is the estimate from the truth?** The simulation also draws the true weight, distance, loading,
empty running and factor of every shipment, so the estimate can be checked. The true total was 1,828 t; the
estimate is 7.1% below it.

| Shipments | Count | Estimated t | True t | Error in total | Tonne-km error | Typical error of one shipment | Range contains the truth |
|---|---|---|---|---|---|---|---|
| All | 4,000 | 1,698 | 1,828 | -7.1% | -0.1% | 13% | 89% |
| A: weight and distance reported | 1,734 | 1,079 | 1,203 | -10.3% | 0.0% | 11% | 95% |
| B: distance estimated | 1,497 | 451 | 447 | +1.0% | +1.7% | 10% | 98% |
| C: weight filled with the mode average | 444 | 89 | 77 | +15.9% | +14.4% | 145% | 39% |
| D: a table default | 325 | 78 | 101 | -22.7% | -22.5% | 45% | 89% |
| C and D together | 769 | 167 | 178 | -6.0% | -6.9% | 70% | 60% |

- The gap in the total comes from the factors, not from the data gaps. Tonne-km is within 0.1% overall. The
  truckload estimate is 12% below its true value, because this simulated year drew a true truckload factor
  above the placeholder, and truckload is 71% of the total.
- Estimating a missing distance from the great-circle distance works in total (+1.7% tonne-km).
- A filled-in weight is tolerable in total and poor shipment by shipment: the typical grade C shipment is off
  by 145%, and its range contains the truth 39% of the time. The total is 16% high because the simulation
  makes lighter shipments more likely to lack a weight, which a mode average cannot see.
- Table defaults were 23% low here: the default distances (1,168 km on average) fall well short of the real
  lanes to Fargo and Bozeman (1,511 km on average over all grade D shipments).
- The low/high range contained the true total, the true total of each of the six modes and of all 72
  mode-months.

How much do these figures depend on the simulated year? Repeating on 20 simulated years, seeds 1 to 20
(`evaluate.seed_check(range(1, 21))`): the total was off by 7.0% on average (from -17.5% to +13.8%), and within
10% in 15 of the 20. Total tonne-km was always within 2.1%. Shipments graded C or D carried 5% to 13% of
emissions and were off by 10.8% in total on average (from -29.4% to +19.1%); a single one of them was typically
off by 70%, against 14% for all shipments. The range contained the true total in 20 of 20 and the truth for 89%
of shipments (57% of those graded C or D). The included year (seed 9) was chosen because it sits close to those
averages.

That the range always held says less than it seems. The simulation draws each mode's true factor around the
placeholder with a spread of about 12%, and the factor ranges reach 21% to 40% below and 29% to 60% above, so a
miss would need an unusual draw. These results show that the arithmetic, the gap-filling and the range behave
as described. They say nothing about whether any factor table is right for real freight.

## Quick start

```bash
git clone https://github.com/MDABDURRAUF/supplylens-freight-emissions.git
cd supplylens-freight-emissions
pip install -e ".[app,dev]"
streamlit run app.py
```

The dashboard opens on the simulated shipments; upload your own shipment CSV, and your own factor table, in
the sidebar.

Command line:

```bash
freight-emissions sample --out shipments.csv
freight-emissions factors --out my_factors.csv
freight-emissions calculate --data shipments.csv --out emissions.csv
freight-emissions summary --data shipments.csv --by mode --out by_mode.csv
freight-emissions hotspots --data shipments.csv --by lane --top 10
freight-emissions quality --data shipments.csv
freight-emissions whatif --data shipments.csv --scenario mode-shift --share 0.5
freight-emissions target --data shipments.csv --reduction 0.10
freight-emissions report --data shipments.csv --out report.html
freight-emissions evaluate --seeds 20
```

Every command that reads shipments takes `--factors my_factors.csv` to use your own factor table. `summary` and
`hotspots` take `--by mode`, `lane`, `carrier`, `customer`, `month`, `origin`, `destination` or `data_quality`.
`whatif` runs `mode-shift`, `consolidate`, `load-factor` or `all`, with the assumptions as options
(`freight-emissions whatif --help`). `evaluate` applies to the simulated data only. Sample outputs are in
[`examples/`](examples).

Python:

```python
import freight_emissions as fe
from freight_emissions import evaluate

shipments = fe.load_shipments("shipments.csv")        # or fe.generate_sample_data()
factors = fe.default_factors()                        # illustrative; or fe.load_factors("my_factors.csv")
result = fe.calculate_emissions(shipments, factors)   # kg CO2e, low/high range and grade per shipment

print(fe.headline(result))
print(fe.explain_shipment(result, "S0002"))           # one shipment's arithmetic in a sentence
print(fe.summarise(result, "mode"))                   # also lane, carrier, customer, month
print(fe.hotspots(result, "lane", top=10))
print(fe.data_quality(result), fe.defaults_share(result))
print(fe.target_sentence(fe.target_progress(result, reduction=0.10)))

shift = fe.mode_shift(result, factors, "truckload", "intermodal", min_distance_km=1200, share=0.5,
                      cost_change=-0.10, extra_transit_days=2)
pool = fe.consolidate_ltl(result, factors, window_days=7, min_fill=0.5)
fuller = fe.improve_load_factor(result, factors, target=0.75)
print(shift.sentence())
print(fe.compare([shift, pool, fuller]))

fe.write_html(fe.build_report(result, factors, note="Simulated data."), "report.html")

simulated, truth = fe.generate_sample_data(with_truth=True)
print(evaluate.accuracy(fe.calculate_emissions(simulated), truth))   # simulated data only
```

## Input data

One CSV file of shipments, one row per shipment. Five columns are required.

| Column | Required | Meaning |
|---|---|---|
| `shipment_id` | yes | Unique identifier |
| `ship_date` | yes | Date the shipment left |
| `mode` | yes | `truckload`, `ltl`, `intermodal`, `air`, `ocean` or `parcel`; TL, FTL, rail, sea and similar are understood |
| `origin`, `destination` | yes | Place names such as `Columbus, OH`; together they are the lane |
| `weight_kg` or `weight_lb` | no | Shipment weight; filled in when blank |
| `distance_km` or `distance_miles` | no | Distance travelled; estimated when blank |
| `carrier`, `customer` | no | For the hotspot rankings |
| `freight_cost_usd`, `transit_days` | no | For the cost and transit side of the what-ifs |
| `load_factor` | no | Share of the vehicle's capacity used, above 0 and up to 1 |
| `empty_running` | no | Share of the vehicle's distance run empty, from 0 to below 1 |
| `origin_lat`, `origin_lon`, `dest_lat`, `dest_lon` | no | Coordinates in degrees, for places outside the built-in table of 36 US metros |

Optionally, your own factor table, one row per mode. A table need not list every mode, but it must list every
mode your shipments use.

| Column | Required | Meaning |
|---|---|---|
| `mode` | yes | One of the six modes |
| `g_per_tkm`, `g_per_tkm_low`, `g_per_tkm_high` | yes | Grams of CO2e per tonne-km, with a low and a high value |
| `reference_load_factor`, `reference_empty_running` | no | The loading and the share of empty distance that the factor assumes |
| `circuity` | no | Route distance over great-circle distance, used when a distance is estimated |
| `default_weight_kg`, `default_distance_km` | no | Last-resort values when nothing better is available |

Files are validated on load. Problems (unknown modes, duplicate identifiers, unreadable dates, negative
weights, a load factor above 1) are reported together with row counts, and nothing is dropped silently.

## How it works

**The calculation.** kg CO2e = weight (t) x distance (km) x factor (g per tonne-km) / 1000. `explain_shipment`
writes it out, for example: "S0002 (Truckload, Dallas, TX -> Fargo, ND): 19.168 t x 1,968 km = 37,722.2
tonne-km x 70 g per tonne-km x 0.714 (load factor 96%, empty running 21% against what the factor assumes) =
1,884.7 kg CO2e (range 1,480.8 to 2,423.2)."

**Load factor and empty running.** A factor is taken to describe a vehicle at a reference load factor with a
reference share of its distance run empty. When a shipment reports its own, the result is multiplied by
*reference load factor / load factor* and by *(1 - reference empty running) / (1 - empty running)*: a half-full
truck is charged more per tonne-km than a full one. Without a reported value the multiplier is 1. A reported
load factor is floored at 10% so that one nearly empty vehicle cannot dominate.

**Gaps.** A missing weight takes the average reported weight of the mode in the same data (when at least 30
shipments of the mode report one). A missing distance is the great-circle distance between origin and
destination times a circuity for the mode (1.20 for truckload by default), using coordinate columns or the
built-in metro table. When neither is possible, the default weight or distance in the factor table is used.

**Data-quality grade.** A: weight and distance both reported. B: weight reported, distance estimated. C:
weight filled with the mode average. D: a weight or distance from the default table. A shipment takes the
grade of its weaker input. `defaults_share` gives the share of emissions behind each kind of gap.

**Range.** The low and high values use the low and high factor. A filled-in input widens them: by 10% for an
estimated distance, 30% for an averaged weight and 50% for a table default (settings in `Rules`). The range on
a total is the sum of the shipment ranges, which assumes that every error falls the same way. It is an outer
range, not a confidence interval.

**Hotspots.** Emissions, share, cumulative share, intensity and the share on defaults for each lane, carrier,
customer, origin, destination or mode, largest first.

**Mode shift.** Shipments of one mode at or above a minimum distance are recalculated in another mode: the
distance is scaled by the two modes' circuity and the new mode's factor applies. A reported load factor is
carried over. The cost change per shipment and the added transit days are inputs, so the trade-off shown is
the one you assumed. The range on the saving takes the least and the most favourable combination of the two
modes' low and high factors.

**LTL consolidation.** LTL shipments on the same lane within a window of days are pooled. A pool that holds at
least two shipments and fills a set share of a truck moves in as few trucks as carry the weight, at the
truckload factor adjusted for how full those trucks are. Cost is trucks times distance times a truckload rate
per km (by default the median observed in the data). Each shipment waits for the last one in its pool.

**Fuller trucks.** Truckloads with a reported load factor below the target are treated as if the same freight
had moved in trucks filled to the target: emissions and truck cost scale by *load factor / target*, with an
assumed wait to build each load.

**Target.** The baseline is the first three months; the target is the baseline less the chosen reduction, due
a year after the last month in the data unless a month is given. The trend is a least-squares line through the
monthly values of intensity (or of total emissions).

**Evaluation.** The simulation draws, for each mode, a true factor around the placeholder; for each carrier, a
small difference from its mode, a loading and an empty-running share; for each lane, a circuity; and for each
shipment a true weight and distance. Records are then degraded: weights go missing (more often for lighter
shipments), some carriers report no distance, and some destinations are not in the metro table.
`evaluate.accuracy` compares the calculation with that truth.

## Limits

- The emission factors shipped here are illustrative placeholders. They are not the published values of any
  agency, standard or reporting programme, and results calculated with them should not be reported.
- The output is an estimate from shipment records. It is not a certified or audited emissions inventory, and
  this project does not check conformity with any reporting standard.
- The sample data is simulated, and its true factors are drawn close to the placeholders. The accuracy figures
  describe how the method behaves under those assumptions, not how accurate it is on real freight.
- One factor per mode. Vehicle type, fuel, refrigeration, container size, aircraft type and carrier-specific
  performance are not modelled unless you build them into your own factor table and mode labels.
- The load-factor adjustment is a plain proportion: it ignores that a lighter vehicle burns somewhat less
  fuel, and an empty kilometre is charged like a loaded one. Load factor is by weight, so freight that fills a
  truck by volume looks under-loaded.
- Great-circle distance times a circuity is a rough stand-in for a routed distance, and the built-in table
  covers 36 metros. The table defaults can be far off, as grade D shows.
- A mode average says little about a single shipment. Do not use grade C or D figures for one shipment, one
  small customer or one thin lane.
- The range on a total adds up shipment ranges and is deliberately wide. It is not a statistical interval, and
  it covers only the factor range and the stated margins, not errors in the records themselves.
- What-ifs do not check capacity, equipment, service commitments or whether freight can physically be
  combined. Cost and transit changes for mode shift and fuller trucks are assumptions you set. The scenarios
  overlap and must not be added together.
- The target trend is a straight line through monthly values. It knows nothing about seasons, growth, changes
  in what is shipped, or partial months at either end of the data.

## Tests

```bash
pytest
```

Twenty-nine tests: emissions, load-factor and empty-running adjustments, gap-filling and ranges checked against
hand-worked numbers, schema errors for shipments and factor tables, data-quality grading, aggregation totals
that reconcile across every dimension, hotspots and the target trend by hand, the three what-ifs by hand, the
range containing the point estimate, the estimate against the simulated truth, a deterministic sample
generator, the report, every command-line subcommand and, where Streamlit is installed, every dashboard page.

## Related projects

- [SupplyLens](https://github.com/MDABDURRAUF/supplylens): supply chain disruption analytics on purchase orders
- [SupplyLens Distribution Optimizer](https://github.com/MDABDURRAUF/supplylens-distribution-optimizer): distribution cost optimization for a US network
- [SupplyLens Shipment Risk](https://github.com/MDABDURRAUF/supplylens-shipment-risk): shipment delay and delivery-risk prediction
- [SupplyLens SME Sourcing Planner](https://github.com/MDABDURRAUF/supplylens-sme-sourcing): landed-cost sourcing for small businesses

## Author

Md Abdur Rauf — ORCID [0000-0002-5105-9892](https://orcid.org/0000-0002-5105-9892)

## License

MIT. See [LICENSE](LICENSE).
