# Solar Panel App

Web app for **solar panel cleaning photo uploads** and **solar meter readings**.
Works on PC and on mobile phones (camera opens directly for photos).

## What it does

| Screen | Who | What |
|---|---|---|
| Dashboard | everyone | Today's status per site (meter readings done, days since last cleaning), units generated in the last 7 days, latest cleaning photos |
| Upload Cleaning | Admin, Operator | Site, date, cleaner name, panels cleaned, remarks + **before** and **after** photos (many at once) |
| Cleaning History | everyone | Filter by site / dates, thumbnails, open a record to see all photos full size, download Excel |
| Enter Reading | Admin, Operator | Meter, date, kWh reading + **photo of the meter**. Shows the last reading and units generated as you type. Blocks a reading lower than the previous one, or a second reading for the same meter on the same day |
| Readings | everyone | All readings with previous reading and **units generated**, total for the filter, meter photos, download Excel. Admin can edit / delete |
| Users (Admin) | Admin | Add users, set roles (Operator / Viewer / Admin), set passwords, deactivate - same as the NPD app |
| Sites & Meters (Admin) | Admin | Add sites and their meters |

**Approval:** every reading and cleaning an Operator submits is *Waiting for approval* until an Approver or Admin
approves it on the **Approvals** page (or rejects it with a reason). Only approved entries count in units generated and
"last cleaned". A rejected entry shows the reason; the person who entered it uses **Correct & resubmit**.
Entries made by an Approver or Admin are approved straight away.

**Photos & Readings:** one page where each day and site is shown together: the meter reading with its photo,
kWh, inverter generation, availability and breakdown, next to that day's before and after cleaning photos.
It shows the last 7 days by default; change the dates or site to see more.

**Daily Generation Report (for management):** each day's reading has the ABT meter reading, the meter's
multiplying factor (MF, set per meter in Sites & Meters), inverter generation, plant and grid availability,
breakdown and remarks. kWh = (today's reading - previous reading) x MF, e.g. 11655 - 11645 = 10 x 400 = 4000 kWh.
The **Daily Report** page writes the WhatsApp message in the usual format, with Copy and Send to WhatsApp buttons.

Roles: **Admin** = superuser. **Approver** = approves / rejects entries. **Operator** = any normal user. **Viewer** = user in the group `Viewer` (read only).

Photos are shrunk in the phone's browser (max 1600 px) before upload, so they upload fast and use little disk.
They are stored in the `media` folder and can only be seen by logged-in users.

## First-time setup

1. Python env: the app uses the same packages as the Gas Meter app (`gasmeter` conda env). On a new PC:
   `conda create -n solarapp python=3.13` then `pip install -r requirements.txt`, and set `CONDA_ENV` in the .bat files.
2. Double-click **create_admin.bat** and choose the Admin username and password.
3. Double-click **run_server.bat**. Open http://localhost:8005 (phones: http://<PC-IP>:8005).
4. Log in, click **Sites & Meters** -> **Sites** -> add your sites; add their meters in the same page.
5. Click **Users** -> **+ Add user** to create logins for cleaners (role Operator) or read-only logins (role Viewer).

## Backup
Copy `db.sqlite3` and the `media` folder.
