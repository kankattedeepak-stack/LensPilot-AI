# Reviewing a returning customer's measurements

A purchase records what was used in the past. The ODIN export contains a region, qualitative facial proportions and historic lens information. It has no measured face width, delivery city or current membership entitlement. A previous frame's width describes the product. PD measures the distance between the pupils. Neither supplies the missing face width.

Use the adapter only after identifying the customer and checking access. The following example runs from the project directory with the fictional sample. It deliberately produces no prescription output.

```python
from datetime import date
from eyewear.customer import history_draft, confirm_profile

draft = history_draft("examples/odin_sample.csv", "C001", date(2026, 12, 19))
assert draft["requires_confirmation"] is True

# Fixture only. In an application, privately show the date and details,
# collect the measured face width and destination, then record confirmation.
profile = confirm_profile(draft, width_mm=140, city="Pune", confirmed=True)
assert profile["lens_kind"] == "single_vision"
```

Call `shop(conn, request, profile, now=now)` with the confirmed profile and current inventory. Request a fresh profile if anything has changed. Attach active membership only from a trusted account service. Keep the draft on the server and the confirmation scoped to the reviewed version. The helper does not authenticate users or verify clinical validity.

## Selection and validation

- The offline reader expects the uploaded ODIN field names and scans the CSV once. It uses the latest valid purchase date on or before the supplied local date. It skips unparseable dates and later purchases.
- Multiple line items on that date must agree on profile fields. A conflicting or malformed selected profile raises `ValueError`. It never falls back to an older prescription after validation fails.
- Both eyes require numeric SPH and CYL. A nonzero cylinder requires an axis from 1 through 180 in this adapter. Blank axis on a zero cylinder is accepted. PD must be present and positive. The draft checks the recorded astigmatism flag against both cylinders and the zero-power label against both eyes.
- Powered entries are proposed as single vision for review because the demo supports only plano and single vision. If the customer needs another lens design, stop and refer for supported fitting. The engine checks the confirmed input again against the selected product and simulated laboratory capabilities.
- The response omits the customer name, ID and product history. It still contains sensitive data. Keep it out of logs, model prompts, shared caches and analytics. For online use, replace the offline scan with a permission-checked lookup indexed by customer ID and descending purchase date. Fetch all rows tied at the latest eligible date.
