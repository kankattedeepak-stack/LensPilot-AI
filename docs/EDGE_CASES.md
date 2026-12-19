# Track 04 · Eight edge-case groups

## A one-minute demo

1. Open **Judge lab → Run edge cases**. Each run creates a separate in-memory inventory. Expand **Two pairs and BOGO** and compare the exact limit with the one-paisa miss. A two-pair result counts as a single cart.
2. Click **Open Ask AI → New chat** and enter *Glasses for long coding hours, nothing too flashy under Rs 500*. Reply **No deadline**, **Pune**, **Use my lenses**, **Use saved fit** and **Black rectangle**. With the original demo profile the assistant keeps the strict cap of ₹499.99 and asks before changing it. No inventory is reserved.
3. Start **New chat**. Ask for *Black rectangle frames for a wide face, under Rs 2000, blue-cut to Pune by Friday*. Select **Use my lenses**, **Use saved fit** and **Choose #1** on the initial demo profile to review the verified total. **Add to cart** rechecks those terms. No order or payment occurs.

Use fictional profiles. The browser's regular cart supports one pair. Two-pair quotes and reservations run inside isolated Python tests and the terminal demo below. The server accepts no custom fixture, price, offer or inventory data through the Judge lab button.

## Reproduce in VS Code

Open the folder containing `server.py` and run any command in the integrated terminal. The test suite starts its own store and does not need the website running.

```powershell
python edge_cases.py
python edge_cases.py --match "Two pairs"
python edge_cases.py --match "Friday"
python edge_cases.py --json > my_edge_report.json
python -m unittest tests.test_edge_suite tests.test_bundles tests.test_lab_edge tests.test_intent_edge -v
python verify_release.py
```

The default run and filtered tests exit nonzero on a failed decision, incorrect price, wrong item, invalid hold, or empty filter. The full release check also requires all eight groups, positive numbers of verified singles and bundles, correct blocks and useful clarifications. A failed regression report from the web lab pauses new storefront holds. Inspect the failed case and run the full checks before restarting. The bundled reference run is in [edge_cases.json](../results/edge_cases.json). A fresh release run writes its own timestamped folder under `results/runs/`.

## What counts as success

| Group | Cases | Example and expected behavior |
|---|---:|---|
| All-in price and offers | 32 | A ₹2,400 frame is ₹2,300 with the public offer or ₹2,160 with an eligible member offer. Do not stack them. Reject at ₹2,159.99 for the member. |
| Lab time and delivery | 50 | Starting Thursday morning, a local plano pair can arrive Friday. One day for prescription or coating pushes it to Saturday. Repeat at the 2 PM cutoff. |
| Store and warehouse | 27 | Test both, either or neither location with stock. A store fee can invalidate the only on-time route. Stale, future or wrong-city rows cannot qualify. |
| Prescription and mount | 11 | Check both principal powers and the lab record. Reject an unsupported rimless job, permit a compatible full rim and flag an unverified lens index. |
| Fit and measurements | 15 | Check the physical width and bridge interval, including a 0.5 mm miss. Ask for measured details for petite requests. Children's fit requires separate review. |
| Conflicting requirements | 7 | When no available option meets either the date or the price, explain both failures. Never propose an unauthorized two-limit change. |
| Two pairs and BOGO | 16 | Thirteen cases call the two-line solver. Three check that a single-pair chat cannot silently collapse a multi-pair request into one. |
| Conversational requests | 8 | Ask one local question for a vague coding request. Preserve recognized constraints across the answer, including a prior budget, coating and deadline. |
| **Total** | **166** | **78 single-pair holds, 4 two-pair holds, 64 correct no-match decisions and 20 clarifications** |

The normal demo coating costs ₹400. A separate unit test temporarily changes the test tariff to ₹500 and checks the proposed ₹1,800 + ₹500 example. It rejects a ₹2,000 cap and verifies a ₹2,300 inclusive cap with no offers or delivery fee. Run it with the following command.

```powershell
python -m unittest tests.test_edge_suite.EvaluationTests.test_alternate_500_rupee_tariff_on_1800_frame -v
```

## Test two pairs from one request

```powershell
python edge_cases.py --bundle "Two pairs, black and brown up to Rs 1200 total" --hold
python edge_cases.py --bundle "Two pairs, black and brown under Rs 1200 total"
python edge_cases.py --bundle "Two pairs, black and brown up to Rs 1200 total" --no-bogo
```

The first command checks two pairs and reserves both in a disposable database. The second misses by one paisa. The third disables the offer. Both of the latter commands report a budget failure. Custom examples are unscored and do not change the 166 labels.

The limited grammar expects “Two pairs”, two descriptions separated by “and”, “plus” or “+”, and a trailing shared limit with “total” or “combined”. The demo uses one confirmed 139 mm oval profile, zero power, Pune and three fictional frames. The black frame A costs ₹1,200. Brown B costs ₹1,100 and brown C costs ₹950. Only A and B qualify together. The lowest total with the offer is ₹1,200 for A and B. Without it, the cheapest combination is A and C for ₹2,150.

The sandbox waives only the cheaper eligible frame. It keeps both sets of lens charges and delivery fees. The paid-lens test is ₹1,200 + ₹1,100 + 2 × (₹300 + ₹400 + ₹49) − ₹1,100 = **₹2,698**. No membership, coupon or other discount stacks. The merchant's actual promotional terms would need a trusted feed.

## How to audit the results

- [edge_fixtures.py](../edge_fixtures.py) contains the expected outcomes, dates, routes, charges and synthetic profiles. It imports no policy functions. Day zero is Thursday, 24 December 2026 in India. The ordinary storefront uses its own clock.
- [edge_cases.py](../edge_cases.py) calls the same Store service as the browser for single pairs. It checks all returned fields, rejection reasons or required clarification wording. It checks that quoting alone creates no holds and that successful reservations use the expected inventory rows. A bundle counts as one request with two lines.
- [bundles.py](../eyewear/bundles.py) keeps the cheapest feasible route per SKU, searches both frame price orderings for eligible partners, then rechecks both lines and the entire receipt. A transaction protects both stock holds. [The bundle tests](../tests/test_bundles.py) compare the optimizer against exhaustive pricing on 100 seeded small catalogs and force a failure during the second write.
- A case passes only for its annotated outcome. Accuracy divides passed cases by all cases. The violation rate divides cases exposing an incorrect cart or unauthorized hold by all cases exposing a cart or hold. With no exposed carts this rate is undefined. A false refusal still fails the case. No-match and clarification results are separate from completed holds.
- Timings include local quote calls and any preceding clarification for that scenario. They exclude database setup, rendering, network and the hold. CPU cost counts quote and hold work across the run, assuming ₹4 per CPU hour, divided by successful carts. No paid model is called. These figures cannot establish cost per paid order.

## Boundaries

All stock, routes, lab limits and discounts are synthetic. The simulated rimless power limit is 4 D. Use actual lab capabilities for each SKU before deployment. The code cannot certify a physical fit or a requested lens index. An unsupported index or coupon needs review. Calendar calculations use days and one cutoff, without holidays or PIN-specific carrier promises. The cases exercise delivery rather than store pickup.

The style follow-up retains unambiguous constraints only for supported phrases about coding, screen time and subtle styling. It re-parses the remaining terms and checks the combined request. New chat begins a fresh search. Restate an unsupported request in full. The suite does not measure arbitrary language, recognition quality on a microphone, official judge performance or live customer behavior.
