---
title: "How to Download AIS (Annual Information Statement) for ITR Filing"
slug: how-to-download-ais-annual-information-statement
code: dlais
meta_description: "Step-by-step guide to downloading your AIS JSON file from the income tax portal for ITR filing. Includes screenshots and troubleshooting."
image: /static/img/blog/how-to-download-ais/hero.svg
read_time: "3 min read"
published: "2026-06-20"
status: published
faqs:
  - ["What is AIS?", "Annual Information Statement — a record of all financial transactions reported to the IT department by banks, brokers, employers, and other entities. It includes salary, interest, dividends, capital gains, property transactions, and TDS from all sources."]
  - ["Why do I need the JSON format?", "Arth needs the JSON file to automatically extract your income data. The PDF version is human-readable but can't be parsed automatically."]
  - ["What if my AIS shows incorrect information?", "You can submit feedback on the income tax portal to dispute incorrect entries. For ITR filing, report what's correct — don't suppress income that actually exists."]
  - ["The download keeps failing — what do I do?", "Try using Chrome or Edge (not Safari). Disable ad blockers temporarily. If the portal is slow, try early morning (before 8 AM) or late night."]
  - ["Is AIS the same as Form 26AS?", "No. AIS is the newer, more comprehensive version. Form 26AS only shows TDS/TCS. AIS shows all reported transactions — interest, dividends, property sales, mutual fund transactions, and more."]
---

Your AIS (Annual Information Statement) contains every financial transaction the IT department knows about — interest, dividends, capital gains, and TDS from all sources. Here's how to download it in 2 minutes.

## Step 1: Login to the Income Tax Portal

Go to [incometax.gov.in](https://www.incometax.gov.in) and login with your PAN and password.

![Login to income tax portal](/static/img/blog/how-to-download-ais/Login_Screen.png)

> **Tip:** If you haven't registered, you'll need your PAN, Aadhaar, and mobile number linked to Aadhaar for OTP verification.

## Step 2: Navigate to AIS

After login, go to: **Services → Annual Information Statement (AIS)**

![Navigate to AIS section](/static/img/blog/how-to-download-ais/AIS-on-income-tax-portal.png)

You'll be redirected to the AIS/TIS portal (compliance.insight.gov.in).

## Step 3: Select Financial Year

Select **FY 2025-26** (for AY 2026-27 filing).

## Step 4: Download as JSON

Click the **Download** button.

![Download AIS button](/static/img/blog/how-to-download-ais/Download-AIS-Button.png)

Then select **JSON format**.

![Select JSON format](/static/img/blog/how-to-download-ais/Download-AIS-JSON.png)

> **Important:** Choose JSON, not PDF. Arth needs the JSON file to automatically extract your income data.

The file will be named something like `AIS_2025-26_ABCDE1234F.json` and will be encrypted.

## Step 5: Upload to Arth

Go to the [Tax Filing tab](/tax) → Documents → AIS card. Upload the JSON file and enter your PAN and Date of Birth — Arth will decrypt and parse it automatically.

![Upload AIS to Arth](/static/img/blog/how-to-download-ais/Upload-at-arth.png)

## Troubleshooting

| Issue | Solution |
|-------|----------|
| "No data available" | AIS data is usually available from June. Try again later if it's early in the filing season. |
| Download button not visible | Try a different browser (Chrome/Edge recommended). Disable ad blockers. |
| Portal keeps logging out | Clear cookies and login again. The session expires after 15 minutes of inactivity. |
| Decryption failed in Arth | Double-check that PAN and DOB match exactly what's on the IT portal. DOB format: DD/MM/YYYY. |
