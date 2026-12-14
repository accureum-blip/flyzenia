# Agency CRM

What a travel agency gets when it is set up as a white-label brand on Flyzenia, what already works, and what is
still to build. The **master CRM** is the Flyzenia console used by the platform team. The **agency** signs in to the
same console and sees only its own brand.

Status key: **Available**, the feature works today. **Partial**, part of it works and the gap is described.
**To build**, the feature does not exist yet.

Decisions this plan is based on (13 Dec 2026):

- Agencies sell **flights, hotels, cars and cruises**, each only when the master CRM enables it for them.
- The **platform collects the customer's payment** and pays each agency its share (markup and fees).
- Agency staff get an **agent desk** to search and book for customers inside the console, as well as their public
  website.

---

## 1. Setting up an agency (master CRM)

| Step | Where | Status |
|---|---|---|
| Create the agency as a brand: name, subdomain, plan with trial, first administrator | Platform → White-label brands → Onboard | Available |
| Choose which suppliers the agency's fares come from | Platform → Flight providers offers a supplier to white-label brands; White-label brands → (agency) → Agency access allows or blocks it for that agency; the agency switches allowed ones on or off under My brand → Suppliers | Available (flights) |
| Choose which products the agency may sell | White-label brands → (agency) → Agency access. The agency switches products on or off within that list under My brand → Brand & settings; taking a product away also takes it off their storefront | Available (only flights can be booked until parts E to G) |
| Choose which website themes the agency may use (all active themes unless unticked) | Platform → White-label brands → Onboard, or later White-label brands → (agency) → Website themes | Available |
| Put the agency live, suspend it, change its plan | Platform → White-label brands | Available |
| Bill the agency (subscription and booking fees, PDF bills, overdue reminders, automatic suspension) | Platform → White-label brands → Billing | Available |

## 2. What the agency can do

### 2.1 Sign-in and users

| Feature | Status |
|---|---|
| Agency administrator and staff sign in to the console and see only their brand (*My brand* menu) | Available |
| Invite, suspend and reactivate agency users; administrator and staff roles | Available |
| Two-step sign-in, password change, sessions | Available |

### 2.2 Website (storefront)

| Feature | Status |
|---|---|
| Website theme: homepage layout and style picked from the themes the platform allows, previewed on the live site first (see *Website themes* below) | Available |
| Own domain with HTTPS, logo, colours, content, currencies | Available: the agency asks for its domain once its logo and name are set; the platform approves it (see *Agency domains* below) |
| Customer accounts, guest checkout, saved travellers, "My trips" | Available |
| Marketing channels the agency can join | Available |

### 2.3 Fares and products

Fares come from the master CRM's supplier connections. The agency never needs its own supplier contracts.

| Product | Status | What is needed |
|---|---|---|
| Flights | Available | Duffel, XML.Agency, and mock in development. Seats and bags are available on Duffel. |
| Hotels | Available with Hotelbeds (needs your Hotelbeds keys) | Hotelbeds connection: hotel search by city, every room and rate per hotel, board, cancellation terms, taxes payable at the hotel, the hotel's own notes, booking, vouchers and cancellation. Test hotels also remain for development. Live use needs Hotelbeds to certify the integration |
| Cars | Available with CarTrawler (needs a CarTrawler partner account) | CarTrawler connection: cars from many rental companies, one-way rentals (return at a different airport), pick-up and drop-off times, driver age, fuel policy and rental desk, booking, vouchers and cancellation. Test cars also remain for development |
| Cruises | Available with Traveltek (needs a Traveltek account) | Traveltek connection: sailings from a port for the chosen length, one offer per cabin type (inside, ocean view, balcony, suite), the cheapest cabin grade of that type with the line's deposit and balance date, booking on a deposit, cancellation. The cruise line assigns the cabin number. Test cruises also remain for development |

Hotels, cars and cruises use the same steps as flights: the customer searches, books, pays by card, and gets a
voucher (one number per guest, in place of e-tickets) by email and as a PDF. Cancellation, refunds, reports and
the agency's earnings work the same way. The master CRM turns each product on for an agency (part A), and the
agency chooses which of those its website sells; its website then shows a search tab for each.

### 2.4 Markup and fees

| Feature | Status |
|---|---|
| Agency adds a markup (percent and/or fixed) and service fees, added to every fare its customers see | Available (flights) |
| Rules stop from a date; existing bookings keep their price | Available |
| Markup per product (a different markup for hotels, cars and cruises) | Available: each rule is for one product; "per passenger" means per guest |
| Markup by route, airline or cabin | Available: a rule can be limited to a route (from/to), an airline and a cabin (airline and cabin for flights only; for hotels, cars and cruises "from" is the city, pick-up place or port) |

How a price is built on an agency site, for example: the supplier fare is 400.00. The agency's markup of 8% adds
32.00, and its service fee adds 10.00. **The customer pays 442.00.**

### 2.5 Search and booking

| Feature | Status |
|---|---|
| Customers search, book and pay on the agency's website | Available (flights) |
| Agency staff search and book for a customer inside the console (agent desk) | Available for flights, hotels, cars and cruises (the products the agency sells): My brand → Agent desk, at the website's prices; the customer pays by a card link emailed to them and opened on the agency's site (cruises: the deposit, then the balance later). Quotes are not built for agency staff |
| Agency customer list: profiles, travellers, booking history | Available: My brand → Customers (the agency's own customers only; staff can add and edit them) |

### 2.6 Payments and the agency's money

The platform's payment gateway takes the customer's card payment. The platform pays the supplier, keeps its own
fees, and owes the agency its markup and service fees.

| Feature | Status |
|---|---|
| Card payment at checkout, refunds on cancellation | Available |
| Agency earnings: markup and fees per ticketed booking, reduced when a booking is refunded | Available: the markup and service fee from the agency's own pricing rules; a refund takes back the same share (My brand → Earnings) |
| Settlement statement: earnings minus the platform's bills, per period | Available: statement by date range with CSV, and what is owed now net of open bills |
| Payouts to the agency's bank account, with payout history | Partial: finance sends the bank transfer and records it (Finance → Agency payouts); open bills in that currency are deducted and marked paid. Automatic bank transfers and a payout schedule are not built (open question 2) |

Using the example above: the customer pays 442.00, the supplier is paid 400.00, and the agency earns 42.00.
The agency's monthly bill from the platform is deducted from its earnings before the payout.

### 2.7 Tickets and documents

| Feature | Status |
|---|---|
| Booking confirmed with the airline, e-ticket numbers issued and emailed | Available |
| Airline schedule changes: customer emailed, accepts new times or cancels | Available (Duffel) |
| Branded e-ticket and itinerary PDF (agency logo and contact details) | Available: agency logo, name, brand colour, contact details and footer; download from the trip page and the console booking page |
| Branded customer receipt or invoice PDF | Available: receipt with the agency logo, fare, service fee, extras, payments (deposit and balance for cruises) and refunds. Tax details on the receipt wait for open question 3 |
| Hotel, car and cruise vouchers | Available: one voucher number per guest, emailed and as a PDF. Cruises booked on a deposit get their vouchers once the balance is paid |

### 2.8 After-sales

| Feature | Status |
|---|---|
| Cancel a booking with the supplier and refund the customer | Available |
| Support tickets between customers and the agency | Available |
| Changes to a booking (dates, names) through support | Partial: requested through support and handled by hand |

### 2.9 Reports

| Feature | Status |
|---|---|
| Sales report: bookings, sales, markup, fees and refunds, by period | Available |
| Earnings and settlement report | Available (My brand → Earnings, with CSV) |
| Reports by product, and CSV export for every agency report | Available: sales grouped by product or filtered to one product (also in saved and scheduled reports); CSV for sales, earnings, payouts and the agent desk's bookings |

---

## 3. Build plan

The parts are ordered so that each one is usable on its own. Flights-only agencies can go live after parts A to C.

| Part | Contents | Why first |
|---|---|---|
| A. Master controls (done) | The master CRM sets each agency's allowed products and suppliers; the agency chooses within them | You control what each agency sells |
| B. Agency earnings and payouts (done) | Earnings per booking, refund adjustments, settlement statement net of platform bills, payout records, earnings report | Needed for "platform collects, pays agency" |
| C. Agency desk and documents (done) | Agent desk and customer list for agency staff; branded e-ticket, itinerary and receipt PDFs | Day-to-day agency work |
| D. Multi-product foundation (done) | One booking pipeline for hotels, cars and cruises with built-in test suppliers: search, booking, payment, vouchers, cancellation, markup per product, reports by product | Shared by hotels, cars and cruises |
| E. Hotels (done, waiting for Hotelbeds keys) | Hotelbeds connection, rooms and rates grouped per hotel, child ages, the hotel's notes and Hotelbeds voucher wording | Most requested after flights |
| F. Cars (done, waiting for a CarTrawler account) | CarTrawler connection, one-way rentals, pick-up and drop-off times, driver age | |
| G. Cruises (done, waiting for a Traveltek account) | Traveltek connection, cabin grades (the line assigns the cabin), deposit now and balance later, balance reminders, unpaid balances flagged for staff | |
| H. Agency polish (done) | Agency logo on e-tickets, vouchers and receipts; markup by airline and cabin; sales by product; CSV for payouts and desk bookings | Needs no supplier or decision |

### Connecting Hotelbeds

1. Get test keys (API key and secret) from the Hotelbeds developer portal.
2. In the master CRM, API connections → Add: choose "Hotelbeds hotels", paste the key and secret, keep the test URL.
3. Test the connection, enable it, and turn it on for the channels that should sell it (b2c, white-label).
4. Allow hotels for an agency (Agency access) and tick hotels in its storefront settings.
5. Before going live, Hotelbeds reviews the booking flow (certification); then switch the URL to the live one and
   use the live keys.

Limits for now: the adults must be spread evenly over the rooms, and searches with children are for one room.
Prices are Hotelbeds net rates in the account's currency; the agency's and platform's hotel markups are added.

### Connecting CarTrawler

1. Sign a partner agreement with CarTrawler; they send the test (and later production) endpoint and a client id.
2. In the master CRM, API connections → Add: choose "CarTrawler car rental", enter the endpoint and client id,
   keep Environment "Test", and set the currency, customers' country and the free-cancellation hours agreed with
   CarTrawler (48 by default).
3. Test the connection (it runs a small search at LHR), enable it and turn it on for b2c and white-label.
4. Allow cars for an agency (Agency access) and tick cars in its storefront settings.
5. Before going live, check a full test booking and cancellation with CarTrawler, including how prepaid rentals
   are paid on your account; then switch the endpoint and Environment to production.

### Connecting Traveltek

1. Sign up with Traveltek for the Fusion API; they set up a site id (sid) for the agency and send the API URL,
   username and password for their test site.
2. In the master CRM, API connections → Add: choose "Traveltek cruises", enter the URL, site id, username and
   password, and the pricing currency.
3. Test the connection (it gets a token and searches sailings 90 days out), enable it and turn it on for b2c and
   white-label.
4. Allow cruises for an agency (Agency access) and tick cruises in its storefront settings.
5. Before going live, check the field mapping against Traveltek's test site (search results, cabin grades with
   deposit and balance date, basket, booking and cancellation answers differ by API version and cruise line), and
   how deposits and balances are settled with Traveltek on your account.

### Cruise deposits and balances

- When the line offers a deposit (sailings far enough ahead), the customer pays only the deposit by card when
  booking. The deposit is the line's deposit share of the fare, applied to the selling price, so the markup and
  fees are split the same way. Closer to sailing, the full price is paid at once.
- The cabin is confirmed with the line straight away and the deposit is captured. Vouchers are issued only when the
  balance is paid.
- The balance is due on the line's date. The customer pays it from the trip page ("Pay balance"); a declined card
  is recorded and can be retried. A reminder email goes out a week before the due date (daily job).
- Staff see unpaid and overdue balances in Bookings (filter "Cruise balance unpaid / overdue"), on the booking page
  and on the agent desk.
- Cancelling before the balance is paid forfeits the deposit: the line's penalty is owed to it, and any rest of
  the deposit stays with the platform as cancellation revenue. After the balance is paid, the line's refund is
  passed on as for any booking.
- Partner bookings paid from a wallet or credit pay the whole net amount at once.

### Agencies created by a distributor: their own brand

A distributor (a wholesaler with a reseller network) creates agencies below it under Reseller network → "Refer a
new partner". The tick box "Let them use their own brand" decides what the agency's customers see. The distributor
can change it later per agency ("Allow own branding" / "Withdraw own branding").

- **Allowed:** the agency's owner or administrators set a name, logo, colour, support email and phone, and a footer
  under My company → Branding. The brand goes on the agency's customers' e-tickets, vouchers and receipts. Booking
  emails go out in the agency's name, with replies to its support email. The partner portal shows its logo.
- **Not allowed, or no brand set yet:** customers see the nearest brand above the agency (its distributor's, if it
  has set one), otherwise the platform's.
- Partners that signed up directly with the platform may always set their own brand.
- Withdrawing keeps the saved brand, so allowing it again restores it.

### Where each CRM lives

Every website carries its own CRM under `/crm`, with its own sign-in page:

| Website | CRM | Who signs in |
|---|---|---|
| Main website: `flyzenia.com` (locally `localhost:3000`) | `flyzenia.com/crm` | Flyzenia staff, B2B partners and corporate users |
| Agency website: `skytravel.flyzenia.com` or its own domain (locally `demo.localhost:3000`) | that address + `/crm` | Only that agency's CRM users (administrators and staff), with its logo on the sign-in page |

- Customers who book on a website sign in on the website itself, never in the CRM. The two keep separate sessions,
  so being signed in on one does not sign you in (or out) on the other.
- Anyone else is refused at an agency's CRM, including Flyzenia staff and other agencies' users. Flyzenia staff
  look after an agency from `flyzenia.com/crm` → White-label brands → (agency), which opens the agency's screens.
- An agency's CRM works from the day it is onboarded (on its platform address), before its website goes live.
- Invitation emails to an agency's users link to that agency's CRM. The platform page for each agency shows its
  website and CRM addresses.

### Agency domains: asked for by the agency, approved by the platform

Every agency's website answers on its platform address (`<code>.<WHITE_LABEL_BASE_DOMAIN>`). For its own domain,
for example `travel.theiragency.com`:

1. **The agency brands itself first.** Under My brand → Brand & settings it adds its logo and brand name. Until then
   My brand → Domains says what is missing and refuses the request.
2. **The agency asks for the domain** under My brand → Domains ("Ask for domain"). It shows as *waiting for
   approval*, with no DNS records yet.
3. **The master CRM reviews it** under Platform → Domain requests. Each request shows the agency's logo, its brand
   name and who asked. Staff with `tenants.manage` approve it or reject it with a reason.
   - **Rejected:** the agency is emailed the reason and sees it on the Domains page. It may remove the request and
     ask again, or ask for another domain. A rejected request does not reserve the name.
   - **Approved:** the agency is emailed the DNS records, which also appear on its Domains page:
     - an **A record** pointing the domain at the server's IP address (`EDGE_IP`);
     - or, for a subdomain, a **CNAME** to `EDGE_HOSTNAME` instead;
     - a **TXT record** `_flyzenia-verify.<domain>` that proves the domain is theirs.
4. **The records are checked automatically** every few minutes for three days ("Check now" checks at once). Once
   they are found the domain is *verified* and the website opens on it. HTTPS is issued on the first visit, and the
   certificate is checked daily.

Staff adding a domain for an agency themselves (opening the brand from White-label brands) skip the approval step.
Domains that were already added before approval existed keep their status.

### Website themes

The platform keeps a library of website themes under Platform → Website themes. A theme is a **homepage layout**
plus a **style**:

| Layout | What it looks like | Built-in styles |
|---|---|---|
| Horizon | Full-width colour band; the search card overlaps it | Classic, Sunset, Emerald, Royal, Noir |
| Split | Message on the left, search on a tinted panel on the right | Coast, Terracotta, Lagoon, Orchid, Slate |
| Spotlight | Tall dark stage with the heading and search centred | Midnight, Aurora, Ruby, Ocean, Graphite |
| Minimal | No banner: a clean heading over the search | Paper, Mint, Sand, Sky, Mono |
| Magazine | Shorter band, trending destinations and inspiration tiles | Voyage, Safari, Tropic, Alpine |

The style sets the font (clean, serif, rounded, geometric or condensed), corners (square, soft or round), page
background (white, warm or cool), header (light, brand colour or dark) and two suggested colours.

- **The platform curates.** Staff with `tenants.manage` can rename any theme, retire it or offer it again, and
  copy a theme to make a new one with other colours, fonts, corners, background or header. A copy keeps its
  layout; new layouts need code. Built-in styles are fixed; copies can be restyled. A retired theme is no longer
  offered, but an agency already using it keeps it until it switches.
- **The platform chooses per agency.** At onboarding every active theme is ticked; untick any the agency should
  not have. The agency's page lists them again later. The theme the agency uses cannot be taken away until it
  switches. A new agency starts on Horizon Classic when it is allowed, otherwise on the first allowed theme.
- **The agency picks.** Under My brand → Theme it sees its allowed themes drawn in its own colours, can open any of
  them on its live website first ("Preview on website": only that browser sees it, for an hour, with a banner to
  stop), and switches with "Use this theme". Its logo, colours and text stay; "Use its colours" takes the theme's
  colours too.

### Promotions (Flyzenia website only)

Promo codes and offers are for customers booking on the Flyzenia website. **Agents never get them**: not on the
agent desk, not on an agency's own website or CRM desk, and not through the API. Platform staff manage them in the
console under Commercials & Finance → Promo codes & offers (`pricing.read` to see, `pricing.manage` to change).

- **Promo code or automatic offer.** A promotion with a code applies when the customer enters it at checkout. One
  without a code applies by itself when the trip matches (the biggest discount if several do). A code replaces the
  automatic offer; they never stack.
- **Discount.** A percentage (optionally capped) or a fixed amount. Amounts, the cap and the minimum trip price are
  in one currency and converted at today's rate when the customer pays in another. The discount comes off the trip
  price (fare, taxes and fees), not seats or bags. On a cruise paid by deposit it comes off the balance.
- **Rules.** Products (flights, hotels, cars, cruises), from and to places, travel dates, bookable from and until,
  total uses, uses per customer (by account or email), first booking only. Bookings that expired unpaid or the
  supplier refused give their use back.
- **On the website.** "Show on home page" lists the promotion under Promo codes & offers on the home page.
  Checkout shows the automatic offer the trip gets and a box to enter a code; the trip page, receipt PDF and the
  console booking page show the discount.
- **Money.** The customer pays the discounted total. At ticketing the discount is booked to the platform's
  "Promotional discounts" account, and sales reports show it and take it off the platform margin. Promotions
  can be paused, resumed, shown or hidden on the home page and ended; they are never deleted, so every booking
  keeps the code it used.

## 4. Open questions

1. **Hotel, car and cruise suppliers:** hotels use Hotelbeds; test keys come from the Hotelbeds developer portal,
   and going live needs a Hotelbeds contract and their certification of the booking flow. Cars use CarTrawler,
   which gives access after a partner agreement. Cruises use Traveltek, which gives access after sign-up.
2. **Payouts:** how often (weekly or monthly), by what method (bank transfer), and is there a minimum amount?
3. **Agency invoices to customers:** should receipts show the agency's company and tax details, and which taxes
   apply to the agency's markup?
4. **Markup limits:** should the master CRM cap how much an agency may add?
