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

## 7. STOP confirmation - NOT USED (owner decision)
The service sends no reply of its own to STOP. When a customer texts STOP (or asks not to be texted), the service:

1. Removes them from all future SMS: it sets `sms_receiving_allowed` to false on every contact with that number and permanently blocks the number in the service. A later change back to true does not unblock it.
2. Stops any open request on their deals (status set to Suppressed, so the reminder never goes out).
3. Documents it on the contact record with a note: "SMS OPT-OUT", the date and time (Eastern), the last 4 digits of the number, that it came in on +1 866-694-1514, that they were removed from all future SMS, and the Aircall message id. There is one note per contact and number, and the note never includes the customer's message text.

There is no re-subscribe by text. Texting again needs new written consent, and someone has to lift the block in the service by hand.

Carriers require toll-free numbers to confirm opt-outs. If Aircall does not already auto-reply to STOP on the 866 line, check with Aircall before going live; that confirmation would come from Aircall, not from this service.

## 8. Quote sent heads-up - APPROVED by the owner 2026-12-13
*Sent by:* a NEW HubSpot workflow (see README, "Quote-sent text"), once per deal, when a New Business deal moves to **Quote Sent**.
*Rules:* only with verified form consent and no opt-out; only while the deal is still in Quote Sent; only if it entered Quote Sent in the last 24 hours; 8am-8pm Eastern and 8am-8pm at the property address, otherwise it waits for the next morning. There is no reminder and no automated reply. If the customer texts back, the deal owner gets a task and answers in Aircall.

```
Hi [First name], this is Chris with The Flood Insurance Guru. Just wanted to let you know we just sent over your flood insurance proposal, so it should be in your email. Sometimes it can hit your spam folder, so I wanted to give you a heads up. Reply STOP to opt out.
```

| Example | Characters | Segments | Rendered |
|---|---|---|---|
| 6-letter name | 261 | 2 | Hi Robert, this is Chris with The Flood Insurance Guru. Just wanted to let you know we just sent over your flood insurance proposal, so it should be in your email. Sometimes it can hit your spam folder, so I wanted to give you a heads up. Reply STOP to opt out. |

Notes: "flood insurance queue" in the request was read as The Flood Insurance Guru. It always says Chris, whoever owns the deal. A quote sent after 8pm gets its text the next morning, so "just sent" can be about 12 hours old.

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
