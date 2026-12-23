# Labelling guide (v1)

File: `labelling/sample_v1.xlsx`, sheet `label`, 600 rows. Fill only the yellow columns.
Label what the **text** says about the **brand in that row**. Star ratings are hidden on purpose: they are the weak labels the models train on, so your labels must come from the text alone.

## The rows
| `kind` | What it is | Notes |
|---|---|---|
| `play_review` | A Play Store review of the brand's app | Always about the brand unless it is clearly about something else |
| `reddit_comparison` | A Reddit post that names two brands | The same post appears **twice**, once per brand: label each row for its own brand |
| `reddit_comment` | A comment from a thread that named the brand | `context` shows the thread title. The comment itself may not be about the brand |

## Columns to fill
1. **`about_brand`**: `yes` / `no`. Does the text say something about this brand, directly or
   clearly by context (e.g. "their support" in a Swiggy thread)? If `no`, leave everything else empty.
2. **`sentiment`**: `negative` / `neutral` / `positive`, the overall stance toward this brand.
3. **Aspect columns**: `neg` / `pos` / `mixed` only for aspects the text actually expresses an
   opinion on. Leave the rest empty. Most rows have 0-2 aspects.
4. **`notes`** (optional): sarcasm, unsure, off-topic, language you could not read.

## Sentiment rules
- Reports a problem, even as a question ("Is Uber down right now?") -> `negative`.
- Praise with one complaint ("good app but delivery late") -> the overall tone decides; mark the
  aspects separately (`delivery_time = neg`).
- Pure information or a how-to question with no opinion -> `neutral`.
- Sarcasm counts as what is meant ("great, 2 hours for 10-minute delivery" -> `negative`).
- In a comparison post, the brand shown as better gets `positive`, the worse one `negative`;
  if the post criticises both, both get `negative`.

## Aspects (same 9 for every category)
| Column | Covers | Examples by category |
|---|---|---|
| `refund` | Money back, refund delay, refund denied | Cancelled order, failed booking, returned item |
| `delivery_time` | Time to arrive and availability | Late delivery, ride pickup wait, no drivers, slot not available |
| `order_accuracy` | Missing, wrong, damaged, expired items | Quick commerce and food mostly; wrong size received |
| `payment` | Payment failure, money deducted, UPI issues | Fintech mostly; checkout failures elsewhere |
| `customer_support` | Support reachability and quality | Chatbot loops, no response, rude agent |
| `price_fees` | Prices, fees, surge, discounts, value | Platform/handling fee, surge pricing, "cheap" |
| `app_tech` | Bugs, crashes, login/OTP, slowness, language settings | Any category |
| `account_kyc` | KYC, account blocked or frozen, verification | Fintech mostly |
| `service_quality` | Quality of the core product or service | Food or item quality, driver behaviour, teaching/content quality, cleanliness |

## Examples from this sample
| Item | Text (shortened) | Label |
|---|---|---|
| S345, gpay_in, Play | "बहुत सुंदर एप्लीकेशन है" (very nice application) | yes, positive |
| S363, meesho, Play | "पुस्तक के लिए सस्ता प्लेटफॉर्म" (cheap platform for books) | yes, positive, price_fees=pos |
| S543, zomato, Play | "हिंदी में जो नहीं सेट होता बस यही दिक्कत है" (only problem: Hindi doesn't get set) | yes, negative, app_tech=neg |
| S488, zomato row | "Swiggy one is a scam... 10km free delivery... zomato pe 1km hai" | yes, positive, price_fees=pos |
| S488 twin, swiggy row | same post | yes, negative, price_fees=neg |
| S121, zomato row | "support is pathetic, zomato said we are just middlemen" | yes, negative, customer_support=neg |
| S305, zepto row | "Zepto: the worst delivery platform yet" | yes, negative, service_quality=neg |
| S305 twin, zomato row | "Zomato ... gets away with charging so much" | yes, negative, price_fees=neg |
| S191, rapido row | "Is Uber/Rapido/Namma Yatri not working right now?" | yes, negative, app_tech=neg |
| S372, uber_in row | "taxi hi nahi mil rahi... more than 30+ minutes to book a cab" | yes, negative, delivery_time=neg |
| S062, myntra and ajio rows | "sabki hi length kam aa rhi h" (all jeans come too short) | yes, negative, service_quality=neg (both rows) |
| S029, phonepe row | Devanagari how-to: getting money back after a wrong transfer | yes, neutral, no aspects |
| S055, blinkit row | Comment defending Zomato in a Zomato thread | no (it is about Zomato, not Blinkit) |
| S591, makemytrip row | Banter about IRCTC in a rant thread | no |
| S263, easemytrip row | Advice on airline web check-in | no |

## Pace
About 30 seconds per row; 600 rows is about 5 hours. Save often. Do the rows in order (sources
are mixed on purpose). If unsure after 30 seconds, pick your best guess and write `unsure` in notes.
