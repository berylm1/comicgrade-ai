# Client demo: ComicGrade AI in five minutes

**Link:** `https://comicgrade-demo.onrender.com` (the exact address is on the **comicgrade-demo** page in Render).

The demo runs the real app on built-in sample books: no sign-in, no backend, nothing that sleeps, nothing that costs money per click. On a laptop it appears inside a phone frame; on a phone it fills the screen. Every screen is marked **DEMO DATA** or **Sample book**. Titles are real comics; grades and dollar values are illustrative.

## Before the meeting

- Open the link once beforehand to make sure it loads.
- On a phone: open it in Safari or Chrome and **Add to Home Screen** so it opens full screen like an app.
- Reloading the page resets the demo, including any book you added during the walkthrough.

## Walkthrough (about 5 minutes)

| # | Screen | What to do | What to say |
|---|---|---|---|
| 1 | **Vault** | Point at the value and the chart; tap **Raw est.** then **Slabbed** | "Your collection's value over time. Raw books and professionally graded ones are kept apart, so the number isn't inflated." |
| 2 | **Vault** | Tap the yellow **Pre-screen pick** card | "It tells you which book is worth sending for professional grading, after fees." |
| 3 | **Comic detail** | Scroll through **Why this grade** and **Should you slab it?** | "Every grade is explained area by area, with a likely range rather than a single number. It's honest that photos can't see inside the book." |
| 4 | **Scan** | Tap the capture button three times (front, back, spine) | "You photograph the front, back and spine. It identifies the book, grades it and values it in seconds." |
| 5 | **Scan result** | Tap **Add to vault** | "One tap and it's in your collection, with the full grade breakdown." |
| 6 | **Collection** | Scroll, try the search box | "Everything you own, grouped by publisher, searchable." |
| 7 | **Insights** | Show **Worth slabbing**, then scroll to the run gaps and the insurance export | "Which books to grade, which issues are missing from your runs and what they cost, and an insurance summary." |

## Likely questions, and honest answers

- **"Is the scanning real?"** Yes. The live app sends the photos to Claude for identification and grading. In our first real test it identified Fantastic Four #52, the first Black Panther, with 98% confidence in about 13 seconds. The demo uses a scripted scan so it works anywhere without a camera.
- **"Where do the prices come from?"** For professionally graded books, GoCollect's market data. Raw-book pricing is sample data today; choosing a real raw-price source is the next decision.
- **"Is it in the App Store?"** Not yet. Today it runs in the phone's browser and can be added to the home screen. An App Store version comes after a framework upgrade.
- **"Is my data private?"** Each account sees only its own books: the server checks every sign-in and scopes every request to that user.
- **"How accurate are the grades?"** They're estimates from photos of the outside of the book, shown as a likely range with a confidence. A formal accuracy benchmark is set up and ready to run.

## Don't

- Don't demo with the live app during a pitch: its free-plan backend may need a minute to wake, and its raw prices are sample data.
- Don't present demo numbers as market values.
