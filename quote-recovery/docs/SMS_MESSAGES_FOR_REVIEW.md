# SMS messages for review

Every text a customer can receive from the quote recovery flow, written out in full.
`[First name]` is the HubSpot contact token. `[Missing Info Summary]` is the deal token the service fills in.
Character counts use a sample first name of 6 letters ("Robert"). Messages use only plain characters (straight apostrophes, plain hyphens), so a segment is 160 characters, or 153 each when a text runs to 2 or more segments. One curly quote or long dash would switch the text to a different character set, where a segment holds only 70 characters (67 each beyond the first).

**Automated texts in use:** only #1 (first request) and #2 (reminder). Every reply is answered by an agent in Aircall, and the service creates a HubSpot task for each matched reply.

**Not sent automatically:** wrong-person replies, contradictions, and anything about coverage, price, carriers or eligibility. Those go to an agent.
**Send window (owner, 2026-12-13):** 8am-8pm Eastern AND 8am-8pm in the time zone of the property address on the deal. The service holds a text until both are true, for the first text and for the reminder 2 days later. The workflow also runs only 8am-8pm Eastern.

## 1. First request - APPROVED (Option A, 2026-12-13)
*Sent by:* Workflow, when the service releases the deal

```
Hi [First name], it's The Flood Insurance Guru about your flood quote. To finish it we need [Missing Info Summary]. Just reply to this text. Reply STOP to opt out.
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| 1 item | 156 | 1 | Hi Robert, it's The Flood Insurance Guru about your flood quote. To finish it we need the year it was built. Just reply to this text. Reply STOP to opt out. |
| 2 items | 179 | 2 | Hi Robert, it's The Flood Insurance Guru about your flood quote. To finish it we need the year it was built and the square footage. Just reply to this text. Reply STOP to opt out. |
| 4 items | 261 | 2 | Hi Robert, it's The Flood Insurance Guru about your flood quote. To finish it we need the year it was built, the square footage, the foundation type (slab, crawl space, basement or piers) and the number of floors. Just reply to this text. Reply STOP to opt out. |

## 2. Reminder - APPROVED (2026-12-13): wording, 2-day delay and send rules

Sent only if **both** are true at send time:
- the customer has not replied with the information. Any matched reply moves SMS info request status off "released" immediately.
- the deal is still in the same stage as when the first text went out. The service checks every 15 minutes, and the workflow branch also requires a monitored stage.

### Approved wording (2-day delay)
*Sent by:* Workflow delay step; re-checks status is still released

```
Hi [First name], a quick reminder from The Flood Insurance Guru: we still need [Missing Info Summary] to finish your flood quote. Just reply here. Reply STOP to opt out.
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| 1 item | 162 | 2 | Hi Robert, a quick reminder from The Flood Insurance Guru: we still need the year it was built to finish your flood quote. Just reply here. Reply STOP to opt out. |
| 2 items | 185 | 2 | Hi Robert, a quick reminder from The Flood Insurance Guru: we still need the year it was built and the square footage to finish your flood quote. Just reply here. Reply STOP to opt out. |
| 4 items | 267 | 2 | Hi Robert, a quick reminder from The Flood Insurance Guru: we still need the year it was built, the square footage, the foundation type (slab, crawl space, basement or piers) and the number of floors to finish your flood quote. Just reply here. Reply STOP to opt out. |

## 3. Thank you - everything received - NOT USED (owner, 2026-12-13: agents reply personally in Aircall)
*Sent by:* Workflow branch when status becomes Completed

```
Thanks, [First name]! That's everything we need. We're finishing your flood quote now and will be in touch soon. - The Flood Insurance Guru
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| - | 133 | 1 | Thanks, Robert! That's everything we need. We're finishing your flood quote now and will be in touch soon. - The Flood Insurance Guru |

## 4. Partial answer - ask for the rest (once) - NOT USED (owner, 2026-12-13: agents reply personally in Aircall)
*Sent by:* Workflow branch when status becomes Partial (new value); summary already shows only what is still missing

```
Thanks, [First name], got it! To finish your flood quote we still need [Missing Info Summary]. Just reply here. - The Flood Insurance Guru
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| 1 item | 131 | 1 | Thanks, Robert, got it! To finish your flood quote we still need the year it was built. Just reply here. - The Flood Insurance Guru |
| 2 items | 154 | 1 | Thanks, Robert, got it! To finish your flood quote we still need the year it was built and the square footage. Just reply here. - The Flood Insurance Guru |
| 4 items | 236 | 2 | Thanks, Robert, got it! To finish your flood quote we still need the year it was built, the square footage, the foundation type (slab, crawl space, basement or piers) and the number of floors. Just reply here. - The Flood Insurance Guru |

## 5. Customer asked a question - NOT USED (owner, 2026-12-13: agents reply personally in Aircall)
*Sent by:* Workflow branch when status becomes Needs human review; an agent then answers personally

```
Thanks, [First name]. An agent from The Flood Insurance Guru will follow up with you shortly.
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| - | 87 | 1 | Thanks, Robert. An agent from The Flood Insurance Guru will follow up with you shortly. |

## 6. Customer doesn't know - NOT USED (owner, 2026-12-13: agents reply personally in Aircall)
*Sent by:* Workflow branch on a new 'Researching' value; never asks again

```
No problem, [First name]. We'll look that up for you. - The Flood Insurance Guru
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| - | 74 | 1 | No problem, Robert. We'll look that up for you. - The Flood Insurance Guru |

## 7. STOP confirmation
*Sent by:* ONLY if the 866 line does not already auto-reply to STOP (test first)

```
The Flood Insurance Guru: You're unsubscribed and won't receive more texts from us.
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| - | 83 | 1 | The Flood Insurance Guru: You're unsubscribed and won't receive more texts from us. |

## Wording the service uses for each missing item

| Missing field | Words in the text |
|---|---|
| Street address | the full property address (street, city, state and ZIP) |
| Property type | whether it's a house, condo or commercial building |
| Occupancy | whether it's your primary home, a second home or a rental |
| Year built | the year it was built |
| Square footage | the square footage |
| Foundation | the foundation type (slab, crawl space, basement or piers) |
| Construction | what the building is made of (wood frame, brick or block) |
| Floors | the number of floors |
| Effective date | your desired policy start date |
| Flood zone | your FEMA flood zone (if you know it) |
