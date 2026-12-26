"""Sample data for trying the app out (SEED_DEMO=true)."""
import os
import random
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from app.api.portal.requests import RateIn, my_rate
from app.api.staff.agreements import AgreementIn, FinaliseIn, create_agreement, finalise
from app.api.staff.bills import ChargeIn, add_charge
from app.api.staff.bookings import CancelBookingIn, StatusIn, booking_status, cancel_booking, create_booking, settle_booking
from app.api.staff.channels import BlockIn, ChannelIn, PricingIn, Season, add_block, add_channel, set_pricing
from app.api.staff.deals import (
    CommissionIn,
    DealIn,
    OfferIn,
    OfferStatus,
    add_offer,
    close_deal,
    create_deal,
    deal_invoice,
    offer_status,
    set_commission,
)
from app.api.staff.finance import CreditIn, ExpenseIn, InvoiceIn, LineIn, PaymentIn, credit_note, new_expense, new_invoice, record_payment
from app.api.staff.investors import (
    DistributeIn,
    InvestmentIn,
    InvestorIn,
    ProjectIn,
    ValuationIn,
    add_investment,
    add_valuation,
    distribute,
    new_investor,
    new_project,
)
from app.api.staff.leases import DepositIn, HandoverIn, LeaseIn, RentIn, create_lease, deposit, handover, receive_rent
from app.api.staff.maintenance import VendorIn, WorkOrderIn, WorkOrderPatch, create_wo, new_vendor, update_wo
from app.api.staff.posts import PostIn, PostPatch, create_post, update_post
from app.api.staff.statements import PaidIn, SettleIn, mark_paid, settle_statement
from app.api.staff.tickets import TicketPatch, WoIn, staff_update, to_work_order
from app.core.clock import IST, ist_day, now_iso, today_ist
from app.core.config import UPLOAD_DIR, logger
from app.core.db import db
from app.core.ids import new_id, next_code
from app.core.notify import notify
from app.core.security import hash_password
from app.core.settings import clear_settings_cache, get_settings
from app.documents.pdf import make_pdf
from app.domain.listings import comparable, geo_fields
from app.domain.rent import period_text
from app.domain.vault import PRESET
from app.services.agreements import prefill
from app.services.bills import pay_bill
from app.services.channels import sync_channel
from app.services.customers import backfill_customers
from app.services.places import ensure_place
from app.services.stays import BookingIn, make_booking
from app.services.tickets import create_ticket, due_after
from app.services.vault import configured, encrypt
from app.setup.core import BRANCHES, CITY_BRANCH

DEMO_DOMAIN = "demo.sellandiamman.test"
DEMO_USERS = [("director", "Karthik Raman"), ("branch_manager", "Priya Sundaram"), ("sales_agent", "Vignesh Kumar"),
              ("property_manager", "Deepa Natarajan"), ("accountant", "Senthil Murugan"), ("marketing", "Divya Prakash"),
              ("shortstay_ops", "Arun Balaji"), ("auditor", "Lakshmi Iyer")]
# role -> (designation, department, branches ([] = all), reports to (role or extra key))
DEMO_PROFILE = {
    "director": ("Managing Director", "Management", [], None),
    "branch_manager": ("Branch Manager – Erode", "Branches", ["br-erode"], "director"),
    "sales_agent": ("Sales Executive", "Sales", ["br-erode"], "branch_manager"),
    "property_manager": ("Property Manager", "Property management", ["br-erode"], "branch_manager"),
    "accountant": ("Accounts Manager", "Finance", [], "director"),
    "marketing": ("Marketing Lead", "Marketing", [], "director"),
    "shortstay_ops": ("Short-Stay Operations Lead", "Short stays", [], "director"),
    "auditor": ("Internal Auditor", "Finance", [], "director"),
}
# key, role, name, email, designation, department, branch, reports to
EXTRA_STAFF = [
    ("bm_pdr", "branch_manager", "Ganesh Palanisamy", "perundurai.manager", "Branch Manager – Perundurai (Head Office)", "Branches",
     "br-perundurai", "director"),
    ("agent_pdr", "sales_agent", "Dinesh Kumar", "perundurai.sales", "Sales Executive – Industrial & SIPCOT", "Sales", "br-perundurai", "bm_pdr"),
    ("bm_sty", "branch_manager", "Revathi Kumar", "sathy.manager", "Branch Manager – Sathyamangalam", "Branches", "br-sathyamangalam", "director"),
    ("bm_kdb", "branch_manager", "Muthusamy K", "kadambur.manager", "Branch In-charge – Kadambur", "Branches", "br-kadambur", "bm_sty"),
    ("bm_nmk", "branch_manager", "Saravanan Muthu", "namakkal.manager", "Branch Manager – Namakkal", "Branches", "br-namakkal", "director"),
    ("agent_nmk", "sales_agent", "Keerthi Vasan", "namakkal.sales", "Sales Executive", "Sales", "br-namakkal", "bm_nmk"),
]


def demo_email(role):
    return f"{role.replace('_', '.')}@{DEMO_DOMAIN}"


def _iso(d, hh=10, mm=0):
    """A stored moment: this time in India, kept in UTC."""
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).astimezone(timezone.utc).isoformat()


def _when(d, hh=10):
    """The time of a visit or follow-up, in India."""
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}T{hh:02d}:00"


def _month_shift(d, n):
    y, m = d.year, d.month + n
    while m <= 0:
        m += 12
        y -= 1
    while m > 12:
        m -= 12
        y += 1
    return d.replace(year=y, month=m, day=1)


PROPS = [
    # code, title, category, transaction, city, locality, pin, lat, lng, price, unit, images, extra
    ("3 BHK Independent Villa", "villa", "sale", "Erode", "Thindal", "638009", 11.3236, 77.6831, 8500000, "total",
     ["/images/villa.jpg", "/images/interior.jpg", "/images/estate.jpg"],
     dict(bedrooms=3, bathrooms=3, built_area=2100, plot_area=2400, furnishing="semi_furnished", featured=True,
          amenities=["Car parking", "Borewell", "Gated community", "East facing"], survey_no="SF 101/2A",
          description_public="A well-ventilated 3 BHK villa in a quiet gated layout at Thindal. East-facing entrance, "
                             "covered car parking, landscaped garden and borewell with corporation water. 5 minutes "
                             "to Thindal Murugan temple and 10 minutes to the Perundurai Road schools.")),
    ("2 BHK Furnished Apartment", "apartment", "rent", "Erode", "Perundurai Road", "638011", 11.3301, 77.6952, 16000,
     "per_month", ["/images/apartment.jpg", "/images/interior.jpg"],
     dict(bedrooms=2, bathrooms=2, built_area=1050, furnishing="furnished", featured=True, service_type="management",
          mgmt_fee_pct=8, amenities=["Lift", "Power backup", "Security", "Covered parking"],
          description_public="Furnished 2 BHK on the 3rd floor with lift, 24x7 power backup and covered parking. "
                             "Wardrobes, modular kitchen and two air-conditioned bedrooms.")),
    ("DTCP Approved Residential Plot", "land", "sale", "Perundurai", "Vijayamangalam", "638056", 11.2369, 77.5009,
     1450000, "total", ["/images/land.jpg"],
     dict(plot_area=1800, amenities=["DTCP approved", "Corner plot", "Tar road"],
          description_public="1,800 sq.ft corner residential plot in a DTCP-approved layout with 30 ft tar road, "
                             "street lights and EB line at the plot.")),
    ("Industrial Shed near SIPCOT", "factory_shed", "lease", "Perundurai", "SIPCOT", "638052", 11.2581, 77.5562,
     180000, "per_month", ["/images/shed.jpg", "/images/warehouse.jpg"],
     dict(built_area=12000, plot_area=20000, featured=True, power_supply="150 HP sanctioned (as provided by owner)",
          loading_access="40 ft container access", parking="Truck parking for 4 vehicles",
          amenities=["3-phase power", "Container access", "Crane-ready columns", "Borewell"],
          description_public="12,000 sq.ft pre-engineered shed with crane-ready columns on a 20,000 sq.ft plot, "
                             "2 km from the SIPCOT Perundurai gate. Suitable for textiles, engineering or storage.")),
    ("Warehouse with Loading Dock", "warehouse", "lease", "Erode", "Chithode", "638102", 11.3934, 77.6652, 95000,
     "per_month", ["/images/warehouse.jpg"],
     dict(built_area=8000, loading_access="2 loading docks", parking="Space for 3 trucks",
          amenities=["3-phase power", "Container access", "Fire hydrant line"],
          description_public="8,000 sq.ft warehouse with two loading docks on the Erode–Bhavani road. 20 ft clear "
                             "height, fire hydrant line and watchman room.")),
    ("Ground-floor Showroom", "shop", "rent", "Erode", "Brough Road", "638001", 11.3441, 77.7201, 65000, "per_month",
     ["/images/commercial.jpg"],
     dict(built_area=1600, service_type="management", mgmt_fee_pct=6,
          amenities=["Main road frontage", "Glass facade", "Washroom"],
          description_public="1,600 sq.ft ground-floor showroom with 32 ft main-road frontage on Brough Road.")),
    ("Serviced Guest House – 2 Bedrooms", "residential", "short_stay", "Erode", "Thindal", "638009", 11.3212, 77.6870,
     3200, "per_night", ["/images/contemporary.jpg", "/images/interior.jpg"],
     dict(bedrooms=2, bathrooms=2, max_guests=5, nightly_rate=3200, mgmt_fee_pct=20, furnishing="furnished",
          service_type="short_stay", featured=True, amenities=["Wi-Fi", "AC", "Kitchen", "Car parking"],
          checkin_instructions="Key box code is shared on the morning of check-in.",
          description_public="Fully furnished short-stay home for families and business travellers. Two AC bedrooms, "
                             "kitchen, Wi-Fi and parking. 15 minutes to Erode Junction.")),
    ("4 BHK Premium House", "residential", "sale", "Erode", "Nasiyanur", "638107", 11.3403, 77.6499, 12500000, "total",
     ["/images/house.jpg", "/images/estate.jpg"],
     dict(bedrooms=4, bathrooms=4, built_area=3200, plot_area=3600, furnishing="unfurnished",
          amenities=["Solar water heater", "Garden", "Car parking", "Rainwater harvesting"],
          description_public="Spacious 4 BHK house on a 3,600 sq.ft plot with solar water heating, a front garden and "
                             "parking for two cars. Close to Nasiyanur Road schools and hospitals.")),
    ("Agricultural Land – 2.5 Acres", "agricultural", "sale", "Perundurai", "Kanjikoil", "638116", 11.3634, 77.5852,
     4500000, "total", ["/images/land2.jpg"],
     dict(plot_area=2.5, area_unit="acres", status="verification_pending", source="owner_submission",
          description_public="2.5 acres with borewell and road access.")),
    ("3 BHK Apartment near Bus Stand", "apartment", "sale", "Erode", "Periyar Nagar", "638001", 11.3521, 77.7272,
     6800000, "total", ["/images/apartment2.jpg", "/images/interior.jpg"],
     dict(bedrooms=3, bathrooms=2, built_area=1450, furnishing="semi_furnished", featured=True,
          amenities=["Lift", "Power backup", "Covered parking", "CCTV"],
          description_public="3 BHK apartment on the 2nd floor, 1,450 sq.ft, five minutes from the Erode central bus "
                             "stand. Covered parking, lift, CCTV and power backup for common areas.")),
    ("Office Space – 1,200 sq.ft", "office", "rent", "Erode", "Surampatti", "638009", 11.3501, 77.7098, 38000,
     "per_month", ["/images/commercial.jpg"],
     dict(built_area=1200, furnishing="semi_furnished", amenities=["Lift", "Power backup", "Car parking"],
          description_public="Semi-furnished office on the first floor with a reception, two cabins and a work area "
                             "for 15. Lift, power backup and car parking.")),
    ("Commercial Plot on Highway", "commercial", "sale", "Perundurai", "Ingur", "638058", 11.2671, 77.6172, 9500000,
     "total", ["/images/land2.jpg"],
     dict(plot_area=10, area_unit="cents", amenities=["Highway frontage", "Corner plot"],
          description_public="10-cent commercial plot with 66 ft frontage on the Erode–Perundurai highway. Suits a "
                             "showroom, hotel or service centre.")),
    ("2 BHK Independent House", "residential", "rent", "Erode", "Villarasampatti", "638107", 11.3121, 77.6602, 14000,
     "per_month", ["/images/house.jpg"],
     dict(bedrooms=2, bathrooms=2, built_area=950, furnishing="unfurnished", service_type="management",
          mgmt_fee_pct=8, amenities=["Car parking", "Borewell"],
          description_public="Independent 2 BHK ground-floor house with a car porch and borewell water.")),
    ("Studio Apartment – Short Stay", "apartment", "short_stay", "Erode", "Karungalpalayam", "638003", 11.3482,
     77.7381, 1800, "per_night", ["/images/interior.jpg"],
     dict(bedrooms=1, bathrooms=1, max_guests=2, nightly_rate=1800, mgmt_fee_pct=18, furnishing="furnished",
          service_type="short_stay", amenities=["Wi-Fi", "AC", "Kitchenette"],
          description_public="Compact studio for solo travellers and couples, with a kitchenette, AC and fast Wi-Fi.")),
    ("3 BHK Villa – Solar", "villa", "sale", "Erode", "Solar", "638002", 11.3101, 77.7252, 7200000, "total",
     ["/images/villa.jpg"],
     dict(bedrooms=3, bathrooms=3, built_area=1900, plot_area=2200, status="closed", closed_as="sold",
          description_public="3 BHK villa near Solar bus stop.")),
    ("Duplex Villa – Moolapalayam", "villa", "sale", "Erode", "Moolapalayam", "638002", 11.3201, 77.7203, 9800000,
     "total", ["/images/estate.jpg"],
     dict(bedrooms=4, bathrooms=4, built_area=2600, plot_area=2400, status="draft",
          description_public="")),
    # branches added in 2026 (map points are approximate)
    ("Riverside Farm Stay – 3 Bedrooms", "residential", "short_stay", "Sathyamangalam", "Bhavanisagar Road", "638401", 11.5101,
     77.2602, 5500, "per_night", ["/images/estate.jpg", "/images/contemporary.jpg", "/images/interior.jpg"],
     dict(bedrooms=3, bathrooms=3, max_guests=8, nightly_rate=5500, mgmt_fee_pct=20, furnishing="furnished",
          service_type="short_stay", featured=True, amenities=["Wi-Fi", "Kitchen", "Garden", "Car parking", "Bonfire area"],
          checkin_instructions="The caretaker meets you at the gate; call 30 minutes before you arrive.",
          description_public="A three-bedroom farm stay among coconut trees on the Bhavanisagar road, for families and groups "
                             "of up to eight. Full kitchen, garden, bonfire area and parking. A good base for the Bhavanisagar "
                             "dam and the Sathyamangalam hills.")),
    ("Farmland with Coconut Grove – 4 Acres", "agricultural", "sale", "Kadambur", "Kadambur", None, None, None, 6400000, "total",
     ["/images/land2.jpg"],
     dict(plot_area=4, area_unit="acres", amenities=["Borewell", "Coconut trees", "EB connection", "Road access"],
          description_public="Four acres of farmland with a coconut grove, a borewell with EB connection and road access. "
                             "Patta in the owner's name; documents available for review.")),
    ("2 BHK House near Namakkal Bus Stand", "residential", "sale", "Namakkal", "Mohanur Road", "637001", 11.2150, 78.1690,
     4200000, "total", ["/images/house.jpg"],
     dict(bedrooms=2, bathrooms=2, built_area=1100, plot_area=1500, furnishing="unfurnished",
          amenities=["Car parking", "Corporation water", "East facing"],
          description_public="Independent 2 BHK house on a 1,500 sq.ft plot off Mohanur Road, ten minutes from the Namakkal "
                             "bus stand. East facing, with car parking and corporation water.")),
    ("Shop on Paramathi Road", "shop", "rent", "Namakkal", "Paramathi Road", "637001", 11.2230, 78.1580, 28000, "per_month",
     ["/images/commercial.jpg"],
     dict(built_area=600, amenities=["Main road frontage", "Rolling shutter", "Washroom"],
          description_public="600 sq.ft ground-floor shop with main-road frontage on Paramathi Road. Suits a pharmacy, mobile "
                             "store or showroom.")),
    ("Residential Plot – Mettupalayam Road", "land", "sale", "Sathyamangalam", "Mettupalayam Road", "638401", 11.4950, 77.2300,
     1250000, "total", ["/images/land.jpg"],
     dict(plot_area=2000, amenities=["DTCP approved", "Tar road", "Street lights"],
          description_public="2,000 sq.ft plot in a DTCP-approved layout on the Sathyamangalam–Mettupalayam road, with tar "
                             "roads and street lights.")),
    ("2 BHK House for Rent – Perundurai", "residential", "rent", "Perundurai", "Perundurai Town", "638052", 11.2760, 77.5880,
     11000, "per_month", ["/images/house.jpg", "/images/interior.jpg"],
     dict(bedrooms=2, bathrooms=1, built_area=900, furnishing="semi_furnished", service_type="management", mgmt_fee_pct=8,
          amenities=["Two-wheeler parking", "Borewell", "Near schools"],
          description_public="Semi-furnished 2 BHK on the first floor, walking distance from Perundurai bus stand and schools. "
                             "Suits a family or staff of SIPCOT units.")),
]
OWNERS = [("R. Shanmugam", False, "individual"), ("Meena Krishnan", False, "individual"),
          ("S. Ravichandran (Dubai)", True, "individual"), ("Kongu Textiles LLP", False, "company"),
          ("Anitha Velusamy", False, "individual"), ("P. Sengottaiyan", False, "individual"),
          ("Lakshmi Agencies", False, "company")]
OWNER_OF = [0, 1, 0, 3, 3, 1, 2, 2, 0, 4, 4, 0, 1, 2, 4, 4, 5, 5, 6, 6, 5, 0]
LEADS = [  # name, source, stage, interest, budget_min, budget_max, locations, requirements, days_ago, followup_days
    ("Ravi Chandran", "website", "new", "buy", 5000000, 9000000, "Thindal, Nasiyanur", "3 BHK villa, east facing", 1, None),
    ("Priya Mohan", "whatsapp", "contacted", "rent", 12000, 18000, "Perundurai Road", "2 BHK furnished near schools", 6, -1),
    ("Kongu Weaves Pvt Ltd", "broker", "qualified", "lease", 100000, 200000, "SIPCOT, Perundurai", "Factory shed 10,000+ sq.ft with 100 HP", 14, 2),
    ("Arvind Subramanian", "referral", "site_visit", "buy", 6000000, 13000000, "Nasiyanur, Thindal", "4 BHK house with garden", 21, 1),
    ("Saranya Devi", "portal", "requirements", "buy", 1000000, 2000000, "Vijayamangalam, Perundurai", "Residential plot DTCP approved", 9, 3),
    ("Mohammed Irfan", "phone", "matched", "rent", 30000, 45000, "Surampatti, Brough Road", "Office space for 15 people", 12, 0),
    ("Gokul Logistics", "campaign", "negotiation", "lease", 80000, 120000, "Chithode, Erode", "Warehouse with loading dock", 30, 2),
    ("Bharathi Ganesan", "walk_in", "won", "buy", 6500000, 7500000, "Solar", "3 BHK villa", 80, None),
    ("Hari Prasad", "social", "lost", "buy", 3000000, 4500000, "Erode", "2 BHK apartment", 40, None),
    ("Nandhini Rajesh", "website", "new", "short_stay", None, None, "Thindal", "Stay for 4 nights in November", 0, None),
    ("Sathish Kumar", "existing_customer", "contacted", "sell", None, None, "Moolapalayam", "Wants to sell duplex villa", 4, -2),
    ("Janani Venkatesh", "website", "qualified", "buy", 5000000, 7000000, "Periyar Nagar, Surampatti", "3 BHK apartment near bus stand", 7, 1),
    ("Sri Murugan Traders", "phone", "won", "rent", 50000, 70000, "Brough Road", "Showroom on main road", 55, None),
    ("Kavitha Arun", "referral", "won", "rent", 30000, 40000, "Surampatti", "Office space", 70, None),
    ("Manikandan S", "website", "qualified", "buy", 3500000, 4500000, "Namakkal, Mohanur Road", "2 BHK house near the bus stand", 5, 1),
    ("Deepika Ramesh", "whatsapp", "new", "short_stay", None, None, "Sathyamangalam", "Weekend farm stay for 8 people", 1, None),
    ("Velan Agro Foods", "phone", "contacted", "buy", 2000000, 7000000, "Kadambur", "Farmland with a water source", 3, 2),
    ("Prakash Medicals", "walk_in", "won", "rent", 25000, 30000, "Namakkal, Paramathi Road", "Shop on the main road", 35, None),
]
LEAD_BRANCH = {"Perundurai": "br-perundurai", "SIPCOT": "br-perundurai", "Vijayamangalam": "br-perundurai",
               "Namakkal": "br-namakkal", "Sathyamangalam": "br-sathyamangalam", "Kadambur": "br-kadambur"}
POSTS = [
    ("Erode property market: what changed in 2026", "market_update", 18,
     "Prices along the Perundurai Road and Thindal belt held steady this year, while plot enquiries around Vijayamangalam rose.",
     "## The short version\n\nResidential prices in the Thindal, Nasiyanur and Perundurai Road belt held steady through 2026. "
     "Demand for ready villas stayed healthy, and well-priced plots in approved layouts around Vijayamangalam and "
     "Ingur moved faster than last year.\n\n## What buyers are asking for\n\n- East-facing 3 BHK villas between ₹70 lakh and ₹1 crore\n"
     "- DTCP or RERA-approved plots under ₹20 lakh\n- Covered parking and reliable borewell water\n\n"
     "## Rentals\n\nFurnished 2 BHK flats near schools on Perundurai Road rent within two to three weeks when priced "
     "realistically. Industrial sheds near SIPCOT continue to see enquiries from textile and engineering units.\n\n"
     "## Our advice\n\nPrice to the market from day one. Listings that start 10–15% above comparable homes usually "
     "sit for months and end up selling for less."),
    ("A buyer's checklist before you pay an advance", "buying_guide", 35,
     "Ten documents and checks to complete before you pay a token advance for a plot or house in Tamil Nadu.",
     "## Before any advance\n\nAn advance creates obligations. Complete these checks first, with your lawyer:\n\n"
     "- **Parent documents** for at least 30 years, and the latest sale deed\n- **Encumbrance certificate** (EC) from the "
     "TNREGINET portal for the full period\n- **Patta, chitta and adangal** matching the seller's name and survey number\n"
     "- **Approval** – DTCP or local-body approved layout and building plan\n- **Property tax and EB receipts** up to date\n\n"
     "## On the site\n\nWalk the boundaries with the survey sketch. Check road width, water source and drainage. Ask "
     "neighbours about any disputes.\n\n## Costs to budget\n\nAdd stamp duty, registration fees, legal fees and our "
     "brokerage to the price. Our team can give you an estimate of these costs before you commit."),
    ("Renting out your home: how property management works", "owner_guide", 52,
     "From finding a tenant to monthly statements, here is what our management service covers for owners.",
     "## What we take care of\n\nWe advertise the property, screen tenants, arrange the rental agreement and handover, "
     "collect rent and coordinate repairs. Every month you receive a statement showing rent collected, our fee, any "
     "maintenance costs and the amount transferred to you.\n\n## Owner funds are kept separate\n\nRent and deposits are "
     "held in a separate owner-funds account and are never counted as our income. Payouts are made by bank transfer "
     "and the reference is recorded on your statement.\n\n## Owner portal\n\nOwners can sign in to see rent status, "
     "statements, maintenance requests and documents at any time – useful if you live outside Erode or abroad."),
    ("Industrial sheds near SIPCOT Perundurai: a quick guide", "area_guide", 70,
     "Power, access and lease terms to check when you lease a factory shed near SIPCOT.",
     "## Power first\n\nConfirm the sanctioned load in HP or kVA with the latest EB bill, and whether the transformer "
     "is shared.\n\n## Access\n\nCheck road width for 40 ft containers, turning space and truck parking.\n\n## Lease terms\n\n"
     "Typical terms are 3–9 years with 5% escalation every year or 15% every three years, and a security deposit of "
     "6–10 months' rent. Agree in writing who pays for repairs to the roof, flooring and electrical panels."),
    ("Draft: Guideline values and what they mean for you", "legal_tax", 0,
     "How guideline values affect stamp duty in Tamil Nadu.", "Draft notes – to be completed."),
]


async def backdate(ref_id, moment, **only):
    """Ledger lines of sample records carry the date the sample is about."""
    await db.ledger_entries.update_many({"ref_id": ref_id, **only}, {"$set": {"posted_at": moment, "day": ist_day(moment)}})


async def seed_demo():
    if os.environ.get("SEED_DEMO") != "true" or await db.properties.count_documents({}) > 0:
        return
    rnd = random.Random(7)
    pw = os.environ["DEMO_PASSWORD"]
    t = today_ist()
    users = {}
    staff = [(role, role, name, demo_email(role), *DEMO_PROFILE[role][:2], DEMO_PROFILE[role][2], DEMO_PROFILE[role][3])
             for role, name in DEMO_USERS]
    staff += [(k, role, name, f"{mail}@{DEMO_DOMAIN}", des, dept, [br], rep) for k, role, name, mail, des, dept, br, rep in EXTRA_STAFF]
    for k, role, name, email, des, dept, brs, _ in staff:
        u = {"id": new_id(), "email": email, "name": name, "role": role, "active": True, "branch_ids": brs,
             "password_hash": await hash_password(pw), "created_at": _iso(t - timedelta(days=120)), "phone": f"+9190000010{len(users):02d}",
             "whatsapp": f"+9190000010{len(users):02d}", "designation": des, "department": dept, "show_in_directory": True,
             "joined_on": (t - timedelta(days=400 + 90 * len(users))).isoformat()}
        await db.users.update_one({"email": u["email"]}, {"$setOnInsert": u}, upsert=True)
        users[k] = await db.users.find_one({"email": u["email"]}, {"_id": 0, "password_hash": 0})
    for k, *_, rep in staff:
        if rep:
            await db.users.update_one({"id": users[k]["id"]}, {"$set": {"reports_to": users[rep]["id"]}})
    admin = await db.users.find_one({"role": "super_admin"}, {"_id": 0, "password_hash": 0}) or users["director"]
    if admin["id"] != users["director"]["id"]:
        await db.users.update_one({"id": admin["id"]}, {"$set": {"designation": "System administrator", "show_in_directory": False}})
    ag, pm, acc, bm, ss = (users[r] for r in ("sales_agent", "property_manager", "accountant", "branch_manager",
                                              "shortstay_ops"))
    director = users["director"]
    BM = {"br-erode": bm, "br-perundurai": users["bm_pdr"], "br-sathyamangalam": users["bm_sty"], "br-kadambur": users["bm_kdb"],
          "br-namakkal": users["bm_nmk"]}
    AGENT = {"br-erode": ag, "br-perundurai": users["agent_pdr"], "br-namakkal": users["agent_nmk"],
             "br-sathyamangalam": users["bm_sty"], "br-kadambur": users["bm_kdb"]}
    for bid, m in BM.items():
        await db.branches.update_one({"id": bid}, {"$set": {"manager_id": m["id"]}})
    owners = []
    for i, (n, nri, kind) in enumerate(OWNERS):
        o = {"id": new_id(), "code": await next_code("owner", "SE-O-"), "name": n, "phone": f"+9190000000{i:02d}",
             "email": f"owner{i}@example.com", "kind": kind, "is_nri": nri, "preferred_contact": "whatsapp",
             "created_at": _iso(t - timedelta(days=150 - i * 7)), "deleted": False}
        owners.append(o)
        await db.owners.insert_one(dict(o))
    # owner portal login for Meena Krishnan (two managed rentals)
    await db.users.update_one({"email": f"owner@{DEMO_DOMAIN}"}, {"$setOnInsert": {
        "id": new_id(), "email": f"owner@{DEMO_DOMAIN}", "name": owners[1]["name"], "role": "owner",
        "owner_id": owners[1]["id"], "active": True, "branch_ids": [], "password_hash": await hash_password(pw),
        "created_at": _iso(t - timedelta(days=60))}}, upsert=True)

    props = []
    for i, (title, cat, tx, city, loc, pin, lat, lng, price, unit, imgs, extra) in enumerate(PROPS):
        extra = dict(extra)
        status = extra.pop("status", "published")
        pub = status in ("published", "under_offer", "closed")
        created = t - timedelta(days=140 - i * 6) if i < 16 else t - timedelta(days=70 - (i - 16) * 9)
        br = CITY_BRANCH[city]
        p = {"id": new_id(), "code": await next_code("property", "SE-P-"), "title": title, "category": cat,
             "transaction": tx, "ownership_type": "third_party", "city": city, "locality": loc, "pincode": pin,
             "price": price, "price_unit": unit,
             "price_on_request": False, "images": imgs, "amenities": extra.pop("amenities", []),
             "area_unit": extra.pop("area_unit", "sq.ft"), "availability": "Immediate", "occupancy": "vacant",
             "status": status, "service_type": extra.pop("service_type", "brokerage"),
             "source": extra.pop("source", "direct"), "owner_id": owners[OWNER_OF[i]]["id"],
             "branch_id": br,
             "assigned_agent": AGENT[br]["id"] if tx in ("sale", "rent", "lease") else None,
             "assigned_manager": (pm if br == "br-erode" else BM[br])["id"] if tx in ("rent", "lease") else (ss["id"] if tx == "short_stay" else None),
             "verification": {"status": "verified", "by": BM[br]["name"], "at": _iso(created + timedelta(days=2))} if status not in (
                 "verification_pending", "draft") else {"status": "pending" if status == "verification_pending" else "not_started"},
             "authorization": {"signed": True, "marketing_authorized": True,
                               "expiry": (t + timedelta(days=25 if i == 4 else 180)).isoformat()} if pub else {},
             "publication_history": [{"at": _iso(created + timedelta(days=3)), "by": BM[br]["name"], "action": "published"}] if pub else [],
             "featured": extra.pop("featured", False), "listing_id": await next_code("listing", "SEL-", 5) if pub else None,
             "published_at": _iso(created + timedelta(days=3)) if pub else None,
             "created_at": _iso(created), "updated_at": _iso(created + timedelta(days=3)), "deleted": False,
             "created_by": BM[br]["id"], **extra}
        p.update(comparable(p))
        p.update(geo_fields(p["id"], {"lat": lat, "lng": lng, "accuracy_m": 500, "source": "map_pin", "captured_at": _iso(created)} if lat else None, "approximate"))
        props.append(p)
        await db.properties.insert_one(dict(p))
        await ensure_place(city, loc, pin, br, "seed")

    # ---------- leads, activities and visits ----------
    leads = []
    for i, (n, src, st, it, bmin, bmax, locs, req, ago, fu) in enumerate(LEADS):
        created = t - timedelta(days=ago)
        lid = new_id()
        lbr = next((b for k, b in LEAD_BRANCH.items() if k in locs), "br-erode")
        lag = AGENT[lbr]
        lead = {"id": lid, "code": await next_code("lead", "SE-LD-", 5), "name": n, "phone": f"+919000000{101 + i}",
                "email": f"lead{i}@example.com" if i % 3 == 0 else None, "source": src, "stage": st, "interest": it,
                "customer_type": "business" if any(w in n for w in ("Ltd", "Logistics", "Traders", "Weaves")) else (
                    "seller" if it == "sell" else "tenant" if it in ("rent", "lease") else "buyer"),
                "budget_min": bmin, "budget_max": bmax, "preferred_locations": locs, "requirements": req,
                "assigned_to": lag["id"] if st != "new" else None, "branch_id": lbr,
                "next_follow_up": _when(t + timedelta(days=fu), 11) if fu is not None else None,
                "lost_reason": "budget_mismatch" if st == "lost" else None, "preferred_contact": "whatsapp",
                "consent": {"marketing": i % 2 == 0, "recorded_at": _iso(created)}, "contacts": [], "deleted": False,
                "created_at": _iso(created, 9 + i % 8), "updated_at": _iso(created + timedelta(days=1)),
                "last_enquiry_at": _iso(created, 9 + i % 8), "closed_at": _iso(min(created + timedelta(days=9), t), 16) if st in ("won", "lost") else None,
                "property_id": None, "property_ids": [], "created_by": None if src == "website" else ag["id"]}
        leads.append(lead)
        await db.leads.insert_one(dict(lead))
        acts = [("created", "Website enquiry" if src == "website" else f"Lead added ({src.replace('_', ' ')})", 0)]
        if st not in ("new",):
            acts += [("call", "Spoke to the customer; shared requirement summary on WhatsApp.", 1)]
        if st in ("qualified", "requirements", "matched", "site_visit", "negotiation", "won"):
            acts += [("whatsapp", "Sent 3 matching listings.", 2), ("stage_change", f"Moved from contacted to {st.replace('_', ' ')}", 3)]
        for k, (kind, note, d) in enumerate(acts):
            await db.lead_activities.insert_one({"id": new_id(), "lead_id": lid, "kind": kind, "notes": note,
                                                 "user_id": None if kind == "created" else lag["id"],
                                                 "user_name": "System" if kind == "created" else lag["name"],
                                                 "created_at": _iso(created + timedelta(days=d), 10 + k)})
    L = leads

    async def visit(lead, prop, when, status, feedback=None, source=None):
        v = {"id": new_id(), "lead_id": lead["id"], "lead_name": lead["name"], "property_id": prop["id"],
             "lead_phone": lead["phone"], "property_title": prop["title"], "property_code": prop["code"], "scheduled_at": when, "status": status,
             "feedback": feedback, "agent_id": AGENT[prop["branch_id"]]["id"] if status != "requested" else prop.get("assigned_agent"),
             "source": source, "created_at": _iso(t - timedelta(days=2)), "updated_at": _iso(t - timedelta(days=2)), "notes": None, "branch_id": prop["branch_id"]}
        await db.site_visits.insert_one(dict(v))
    await visit(L[3], props[7], _when(t - timedelta(days=5), 11), "completed", "Liked the garden; wants a price revision.")
    await visit(L[3], props[0], _when(t + timedelta(days=1), 16), "scheduled")
    await visit(L[2], props[3], _when(t + timedelta(days=2), 11), "scheduled")
    await visit(L[11], props[9], _when(t + timedelta(days=3), 10), "requested", source="website")
    await visit(L[0], props[0], _when(t + timedelta(days=4), 17), "requested", source="website")
    await visit(L[5], props[10], _when(t - timedelta(days=3), 15), "completed", "Needs 2 more cabins; considering.")
    await visit(L[14], props[18], _when(t + timedelta(days=2), 11), "scheduled")

    # ---------- deals ----------
    async def make_deal(lead, prop, kind, offer, com, signed=True, close=False, splits=None, days_ago=0):
        a_, m_ = AGENT[prop["branch_id"]], BM[prop["branch_id"]]
        await db.properties.update_one({"id": prop["id"], "status": "closed"}, {"$set": {"status": "published"}})  # it was on the market then
        d = await create_deal(DealIn(title=f"{lead['name']} – {prop['title']}", deal_type=kind,
                                                 property_id=prop["id"], lead_id=lead["id"], buyer_name=lead["name"],
                                                 buyer_phone=lead["phone"], seller_name=next(
                                                     o["name"] for o in owners if o["id"] == prop["owner_id"])), a_)
        if offer:
            o = await add_offer(d["id"], OfferIn(amount=offer, party=lead["name"]), a_)
            await offer_status(d["id"], o["id"], OfferStatus(status="accepted"), a_)
        if com:
            await set_commission(d["id"], CommissionIn(**com, agreement_signed=signed, splits=splits or []), m_)
        if close:
            await close_deal(d["id"], m_)
            when = _iso(t - timedelta(days=days_ago), 15)
            await db.deals.update_one({"id": d["id"]}, {"$set": {"closed_at": when, "closed_on": ist_day(when), "created_at": _iso(t - timedelta(days=days_ago + 20))}})
            await db.leads.update_one({"id": lead["id"]}, {"$set": {"closed_at": when}})
        return d
    d1 = await make_deal(L[7], props[14], "sale", 7000000, {"type": "percent", "value": 2, "payer": "R. Shanmugam"},
                         close=True, splits=[{"party": "Erode Realty Partners", "kind": "co_broker", "percent": 20}], days_ago=62)
    d2 = await make_deal(L[13], props[10], "rent", 38000, {"type": "months_rent", "value": 1, "payer": "Anitha Velusamy"},
                         close=True, days_ago=40)
    d3 = await make_deal(L[12], props[5], "rent", 65000, {"type": "months_rent", "value": 1, "payer": "Sri Murugan Traders"},
                         close=True, days_ago=8)
    d6 = await make_deal(L[17], props[19], "rent", 28000, {"type": "months_rent", "value": 1, "payer": "Prakash Medicals"},
                         close=True, days_ago=30)
    await db.properties.update_one({"id": props[19]["id"]}, {"$set": {"occupancy": "occupied"}})
    d4 = await make_deal(L[3], props[7], "sale", 11800000, {"type": "percent", "value": 1.5, "payer": "S. Ravichandran (Dubai)"})
    d5 = await make_deal(L[6], props[4], "lease", None, None)
    await add_offer(d5["id"], OfferIn(amount=88000, party="Gokul Logistics", terms="3-year lease, 5% yearly escalation"), ag)
    # closed deals took the villa, the office and the showroom off the market
    await db.properties.update_one({"id": props[10]["id"]}, {"$set": {"occupancy": "occupied"}})
    # sales agent asks for a commission change on the open sale -> needs a director's approval
    await set_commission(d4["id"], CommissionIn(type="percent", value=1.25, payer="S. Ravichandran (Dubai)",
                                                             agreement_signed=True, reason="Owner asked for a lower rate after the price revision"), ag)

    # invoices & payments for closed deals
    def key():
        return new_id()
    inv1 = await deal_invoice(d1["id"], acc)
    inv2 = await deal_invoice(d2["id"], acc)
    inv3 = await deal_invoice(d3["id"], acc)
    inv6 = await deal_invoice(d6["id"], acc)
    p6 = await record_payment(inv6["id"], PaymentIn(amount=inv6["total"], method="upi", reference="UPI-77120",
                                                             date=(t - timedelta(days=26)).isoformat(), idempotency_key=key()), acc)
    p1 = await record_payment(inv1["id"], PaymentIn(amount=inv1["total"], method="bank_transfer", reference="UTR4421980",
                                                             date=(t - timedelta(days=50)).isoformat(), idempotency_key=key()), acc)
    p2 = await record_payment(inv2["id"], PaymentIn(amount=20000, method="upi", reference="UPI-88231",
                                                             date=(t - timedelta(days=30)).isoformat(), idempotency_key=key()), acc)
    for inv, days in ((inv1, 62), (inv2, 40), (inv3, 8), (inv6, 30)):
        issued = t - timedelta(days=days)
        await db.invoices.update_one({"id": inv["id"]}, {"$set": {"issue_date": issued.isoformat(),
                                                                   "due_date": (issued + timedelta(days=15)).isoformat(),
                                                                   "created_at": _iso(issued, 16)}})
    for pay, days in ((p1, 50), (p2, 30), (p6, 26)):
        await backdate(pay["invoice_id"], _iso(t - timedelta(days=days), 12), account={"$regex": "^revenue:"})
    mk = await new_invoice(InvoiceIn(type="marketing", customer_name="Kongu Textiles LLP",
                                             lines=[LineIn(description="Professional photography & walkthrough video – industrial shed", qty=1, rate=12000)]), acc)
    await record_payment(mk["id"], PaymentIn(amount=12000, method="upi", date=(t - timedelta(days=20)).isoformat(),
                                                           reference="UPI-90012", idempotency_key=key()), acc)
    await backdate(mk["id"], _iso(t - timedelta(days=20), 12))
    await db.invoices.update_one({"id": mk["id"]}, {"$set": {"issue_date": (t - timedelta(days=24)).isoformat(),
                                                             "due_date": (t - timedelta(days=9)).isoformat()}})

    # ---------- leases, rent, deposits ----------
    async def make_lease(prop, tenant, phone, rent, deposit_amount, fee, months_ago, kind="residential", tkind="individual",
                         unpaid_last=1):
        start = _month_shift(t, -months_ago)
        end = _month_shift(start, 11) - timedelta(days=1)  # the usual 11-month agreement
        ls = await create_lease(LeaseIn(property_id=prop["id"], tenant_name=tenant, tenant_phone=phone,
                                                tenant_kind=tkind, lease_type=kind, start_date=start.isoformat(),
                                                end_date=end.isoformat(), rent=rent, due_day=5, deposit=deposit_amount,
                                                escalation_pct=5, escalation_every_months=12, mgmt_fee_pct=fee,
                                                manager_id=pm["id"]), pm)
        await db.leases.update_one({"id": ls["id"]}, {"$set": {"created_at": _iso(start - timedelta(days=5))}})
        await deposit(ls["id"], DepositIn(amount=deposit_amount, direction="in", reason="Security deposit",
                                                  idempotency_key=key()), pm)
        await backdate(ls["id"], _iso(start - timedelta(days=3), 12), ledger="deposits")
        for s in ls["schedule"][: months_ago + 1 - unpaid_last]:
            due = datetime.fromisoformat(s["due_date"]).date()
            paid_on = min(due + timedelta(days=rnd.randint(-2, 4)), t)
            got = await receive_rent(ls["id"], RentIn(period=s["period"], amount=s["amount"], method="upi", reference=f"UPI-{rnd.randint(10000, 99999)}",
                                                      date=paid_on.isoformat(), idempotency_key=key()), pm)
            rp = got["receipts"][0]
            await db.rent_payments.update_one({"id": rp["id"]}, {"$set": {"created_at": _iso(paid_on, 13)}})
            await backdate(rp["id"], _iso(paid_on, 13))
        return ls
    ls1 = await make_lease(props[1], "Ramesh & Anu Kannan", "+919000000050", 16000, 50000, 8, 4, unpaid_last=0)
    ls2 = await make_lease(props[5], "Sri Murugan Traders", "+919000000113", 65000, 300000, 6, 2, kind="commercial",
                           tkind="business", unpaid_last=1)
    await handover(ls1["id"], HandoverIn(kind="move_in", date=ls1["start_date"], meter_readings="EB 4521 · Water 118",
                                                 notes="Freshly painted. 2 ACs, wardrobes and kitchen fittings in working order."), pm)
    await handover(ls2["id"], HandoverIn(kind="move_in", date=ls2["start_date"], meter_readings="EB 10422",
                                                 notes="Glass façade cleaned, shutter serviced."), pm)

    # sample documents (generated PDFs), two of them shared with the owner portal
    company = await get_settings()
    docs = [
        (props[1], "property", props[1]["id"], "inspection_report", "Move-in inspection – 2 BHK Furnished Apartment.pdf", True,
         make_pdf("Move-in Inspection Report", company, [("Property", props[1]["title"]), ("Lease", ls1["code"]), ("Tenant", "Ramesh & Anu Kannan"), ("Inspected on", ls1["start_date"]), ("Inspected by", pm["name"])],
                  ["Area", "Condition", "Notes"], [["Living room", "Good", "Freshly painted, 1 AC working"], ["Kitchen", "Good", "Modular fittings, chimney serviced"], ["Bedroom 1", "Good", "Wardrobe locks working"], ["Bedroom 2", "Good", "AC serviced"], ["Bathrooms", "Good", "No leaks"], ["Meters", "-", "EB 4521 · Water 118"]], [],
                  "Signed copies are kept on file. Photos are attached to the property record.")),
        (props[0], "property", props[0]["id"], "owner_authorization", "Marketing authorisation – 3 BHK Villa Thindal.pdf", False,
         make_pdf("Owner Marketing Authorisation", company, [("Property", props[0]["title"]), ("Owner", owners[0]["name"]), ("Valid until", props[0]["authorization"].get("expiry", "-")), ("Commission", "As per brokerage agreement")], [], [], [],
                  "The owner authorises Sellandiamman Estates to advertise this property on its website and partner portals.")),
        (owners[1], "owner", owners[1]["id"], "management_agreement", "Property management agreement – Meena Krishnan.pdf", True,
         make_pdf("Property Management Agreement (summary)", company, [("Owner", owners[1]["name"]), ("Properties", "2 BHK Furnished Apartment; Ground-floor Showroom"), ("Management fee", "8% (residential), 6% (commercial) of rent collected"), ("Statements", "Monthly, by the 5th"), ("Payouts", "Bank transfer after settlement")], [], [], [],
                  "Summary for the owner portal. The signed agreement is held at the Erode office.")),
    ]
    for ent, etype, eid, dtype, fname, shared, pdf_bytes in docs:
        stored = new_id()
        (UPLOAD_DIR / stored).write_bytes(pdf_bytes)
        await db.documents.insert_one({"id": new_id(), "stored_name": stored, "size": len(pdf_bytes), "content_type": "application/pdf",
                                       "original_name": fname, "entity_type": etype, "entity_id": eid, "doc_type": dtype,
                                       "expiry_date": ent.get("authorization", {}).get("expiry") if dtype == "owner_authorization" else None,
                                       "notes": None, "version": 1, "is_latest": True, "previous_id": None, "public_approved": False,
                                       "share_with_owner": shared, "uploaded_by": pm["id"], "uploaded_by_name": pm["name"],
                                       "created_at": _iso(t - timedelta(days=20))})

    # maintenance
    v1 = await new_vendor(VendorIn(name="Velu Plumbing Services", phone="+919000000201", trade="Plumbing"), pm)
    v2 = await new_vendor(VendorIn(name="Sakthi Electricals", phone="+919000000202", trade="Electrical", gstin="33ABCDE1234F1Z5"), pm)
    await new_vendor(VendorIn(name="Clean Nest Housekeeping", phone="+919000000203", trade="Cleaning"), pm)
    w1 = await create_wo(WorkOrderIn(property_id=props[1]["id"], title="Kitchen sink leak", category="plumbing",
                                             priority="high", vendor_id=v1["id"], quote_amount=1800, charge_to="owner",
                                             reported_by="Tenant (Ramesh)"), pm)
    last_month = _month_shift(t, -1)
    done_on = last_month.replace(day=18)
    await db.work_orders.update_one({"id": w1["id"]}, {"$set": {"created_at": _iso(last_month.replace(day=16), 10)}})
    await update_wo(w1["id"], WorkOrderPatch(status="in_progress"), pm)
    await update_wo(w1["id"], WorkOrderPatch(status="completed", actual_cost=1650, completed_on=done_on.isoformat(), note="Replaced waste coupling"), pm)
    await db.work_orders.update_one({"id": w1["id"]}, {"$set": {"completed_at": _iso(done_on, 12),
                                                                "created_at": _iso(last_month.replace(day=16), 10)}})
    await backdate(w1["id"], _iso(last_month.replace(day=18), 12))
    await create_wo(WorkOrderIn(property_id=props[5]["id"], title="Shutter motor making noise", category="electrical",
                                        priority="medium", vendor_id=v2["id"], quote_amount=4500, charge_to="owner",
                                        due_date=(t + timedelta(days=3)).isoformat()), pm)
    await create_wo(WorkOrderIn(property_id=props[6]["id"], title="AC service before festival bookings",
                                        category="appliance", priority="medium", charge_to="owner",
                                        due_date=(t - timedelta(days=1)).isoformat()), pm)
    await create_wo(WorkOrderIn(property_id=props[12]["id"], title="Repaint before listing", category="painting",
                                        priority="low", charge_to="owner", quote_amount=22000), pm)

    # owner statements: last month settled & paid, the month before settled awaiting transfer
    for m_off, pay_ref in ((-2, "NEFT N2810234"), (-1, None)):
        month = _month_shift(t, m_off).strftime("%Y-%m")
        try:
            st = await settle_statement(owners[1]["id"], SettleIn(month=month), pm)
        except HTTPException:
            continue
        settle_day = _month_shift(t, m_off + 1).replace(day=3)
        await db.owner_statements.update_one({"id": st["id"]}, {"$set": {"created_at": _iso(settle_day, 11)}})
        await backdate(st["id"], _iso(settle_day, 11))
        if pay_ref:
            await mark_paid(st["id"], PaidIn(reference=pay_ref, date=(settle_day + timedelta(days=1)).isoformat()), acc)
            await db.owner_statements.update_one({"id": st["id"]}, {"$set": {"paid_at": _iso(settle_day + timedelta(days=1), 15)}})
            await backdate(st["id"], _iso(settle_day + timedelta(days=1), 15), account="owner_payout")

    # ---------- short stays ----------
    async def stay(prop, guest, phone, ci_days, nights, platform="direct", pfee_pct=0, status="confirmed", settle=False,
                   guests=2, rate=None):
        ci = t + timedelta(days=ci_days)
        rate = rate or prop["nightly_rate"]
        gross = rate * nights + 600
        b = await create_booking(BookingIn(property_id=prop["id"], guest_name=guest, guest_phone=phone, guests=guests,
                                                   check_in=ci.isoformat(), check_out=(ci + timedelta(days=nights)).isoformat(),
                                                   nightly_rate=rate, cleaning_fee=600, platform=platform,
                                                   platform_fee=round(gross * pfee_pct / 100), operating_costs=400 * nights,
                                                   source_ref="HM-" + str(rnd.randint(1000, 9999)) if platform != "direct" else None), ss)
        await db.bookings.update_one({"id": b["id"]}, {"$set": {"created_at": _iso(ci - timedelta(days=10), 14)}})
        if status in ("checked_in", "completed"):
            await booking_status(b["id"], StatusIn(status="checked_in"), ss)
        if status == "completed":
            await booking_status(b["id"], StatusIn(status="completed"), ss)
            if settle:
                await settle_booking(b["id"], ss)
                await db.bookings.update_one({"id": b["id"]}, {"$set": {"settled_on": (ci + timedelta(days=nights + 1)).isoformat()}})
                await backdate(b["id"], _iso(ci + timedelta(days=nights + 1), 12))
        return b
    await stay(props[6], "Rahul Mehta", "+919000000301", -58, 3, "airbnb", 15, "completed", True, 4)
    await stay(props[6], "Sowmya & family", "+919000000302", -33, 4, "direct", 0, "completed", True, 5)
    await stay(props[13], "Ajay Singh", "+919000000303", -26, 5, "booking_com", 17, "completed", True, 1)
    await stay(props[6], "Thomas Mathew", "+919000000304", -12, 2, "makemytrip", 18, "completed", False, 3)
    await stay(props[13], "Keerthana R", "+919000000305", -1, 3, "airbnb", 15, "checked_in", False, 2)
    await stay(props[6], "Vivek Anand", "+919000000306", 6, 3, "direct", 0, "confirmed", False, 4)
    await stay(props[6], "Neha Kapoor", "+919000000307", 14, 2, "airbnb", 15, "confirmed", False, 2)
    b_c = await stay(props[13], "Imran Khan", "+919000000308", 20, 2, "direct", 0, "confirmed", False, 2)
    await cancel_booking(b_c["id"], CancelBookingIn(reason="Guest changed travel plans", refund_amount=1500), ss)
    await stay(props[16], "Harish & friends", "+919000000309", -20, 2, "airbnb", 15, "completed", True, 7, 6500)
    await stay(props[16], "Meenakshi Sundar", "+919000000310", -9, 3, "direct", 0, "completed", True, 6)
    await stay(props[16], "Rohit Varma", "+919000000311", 9, 2, "agoda", 18, "confirmed", False, 5)

    # one calendar per home, shared with the booking platforms (iCal links); pricing with weekend and festival rates
    def season(name, m1, d1, m2, d2, rate):
        y = t.year
        s_, e_ = datetime(y, m1, d1).date(), datetime(y + (1 if m2 < m1 else 0), m2, d2).date()
        if e_ < t:
            s_, e_ = s_.replace(year=s_.year + 1), e_.replace(year=e_.year + 1)
        return Season(name=name, start=s_.isoformat(), end=e_.isoformat(), rate=rate)
    await set_pricing(props[6]["id"], PricingIn(base_rate=3200, weekend_rate=3800, cleaning_fee=600, min_nights=1,
                                                          weekly_discount_pct=10, included_guests=4, extra_guest_fee=300,
                                                          seasons=[season("Christmas & New Year", 12, 24, 1, 1, 4200),
                                                                   season("Pongal", 1, 13, 1, 17, 4500)]), ss)
    await set_pricing(props[13]["id"], PricingIn(base_rate=1800, weekend_rate=2100, cleaning_fee=300, min_nights=1,
                                                           weekly_discount_pct=12, monthly_discount_pct=30, included_guests=2), ss)
    await set_pricing(props[16]["id"], PricingIn(base_rate=5500, weekend_rate=6500, cleaning_fee=1000, min_nights=1,
                                                           included_guests=6, extra_guest_fee=500,
                                                           seasons=[season("Christmas & New Year", 12, 24, 1, 1, 7500)]), ss)
    channels = {}
    for prop, plats in ((props[6], ("airbnb", "booking_com", "makemytrip")), (props[13], ("airbnb", "booking_com")),
                        (props[16], ("airbnb", "agoda"))):
        for pl in plats:
            channels[(prop["id"], pl)] = await add_channel(ChannelIn(property_id=prop["id"], platform=pl), ss)

    def ics(events):
        out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Sample platform//EN"]
        for uid, a_, b_, summary in events:
            out += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTART;VALUE=DATE:{(t + timedelta(days=a_)).strftime('%Y%m%d')}",
                    f"DTEND;VALUE=DATE:{(t + timedelta(days=b_)).strftime('%Y%m%d')}", f"SUMMARY:{summary}", "END:VEVENT"]
        return "\r\n".join(out + ["END:VCALENDAR"])
    # Airbnb: a new reservation (guest details to be added) and owner-closed dates; Booking.com: a clash with a direct booking
    await sync_channel(channels[(props[6]["id"], "airbnb")],
                            ics([("HMABC123@airbnb.com", 20, 23, "Reserved"), ("blk-1@airbnb.com", 30, 32, "Airbnb (Not available)")]))
    await sync_channel(channels[(props[6]["id"], "booking_com")], ics([("bk-5512@booking.com", 45, 47, "CLOSED - Not available")]))
    await sync_channel(channels[(props[6]["id"], "makemytrip")], ics([("mmt-88412@makemytrip.com", 7, 9, "Reserved")]))
    await sync_channel(channels[(props[16]["id"], "airbnb")], ics([("HMXYZ789@airbnb.com", 16, 18, "Reserved")]))
    await add_block(BlockIn(property_id=props[16]["id"], start=(t + timedelta(days=40)).isoformat(),
                                      end=(t + timedelta(days=43)).isoformat(), reason="owner_stay", note="Owner's family visit"), ss)
    # a guest asked for dates on the website and is waiting for a call back
    req = await make_booking(BookingIn(property_id=props[16]["id"], guest_name="Deepika Ramesh", guest_phone=L[15]["phone"],
                                               guests=8, check_in=(t + timedelta(days=24)).isoformat(),
                                               check_out=(t + timedelta(days=26)).isoformat(), nightly_rate=6000, cleaning_fee=1000,
                                               platform="website", platform_fee=0, notes="Weekend trip with cousins; vegetarian cook if possible"),
                                 None, "requested", "website", {"lead_id": L[15]["id"], "quote_total": 14000})
    await db.bookings.update_one({"id": req["id"]}, {"$set": {"created_at": _iso(t - timedelta(days=1), 19)}})

    # ---------- company expenses (last six months) ----------
    branch_costs = [("br-erode", 18000, 12000, 6000), ("br-perundurai", 20000, 12000, 5000), ("br-sathyamangalam", 8000, 6000, 2000),
                    ("br-namakkal", 9000, 6000, 2500), ("br-kadambur", 5000, 3000, 1000)]
    for m in range(5, -1, -1):
        mday = _month_shift(t, -m)
        for br, rent, staff_cost, ads in branch_costs:
            town = next(b["name"] for b in BRANCHES if b["id"] == br)
            for cat, desc, amt in (("office_rent", f"{town} office rent", rent), ("salaries", f"{town} field staff incentives", staff_cost + m * 500),
                                   ("marketing", f"{town} listing ads (Facebook & Instagram)", ads + (m % 3) * 500),
                                   ("software", f"{town} phone & internet", 2400 if br != "br-kadambur" else 1200)):
                day = min(mday.replace(day=7 if cat != "marketing" else 15), t)
                e = await new_expense(ExpenseIn(date=day.isoformat(), category=cat, description=desc, amount=amt, branch_id=br,
                                                        vendor="Meta Platforms" if cat == "marketing" else None), acc)
                await backdate(e["id"], _iso(day, 18))
    # older brokerage income for a fuller 6-month trend
    for m, amt, who, br in ((5, 45000, "Ravi Textiles", "br-perundurai"), (4, 62000, "Sundar & Co", "br-erode"),
                            (3, 38000, "Velmurugan K", "br-sathyamangalam"), (2, 54000, "Sri Kumaran Spinning Mills", "br-perundurai"),
                            (1, 26000, "Gowtham R", "br-namakkal"), (2, 18000, "Selvi Farms", "br-kadambur"),
                            (1, 72000, "Arun Engineering Works", "br-perundurai"), (0, 31000, "Malar Textiles", "br-erode"),
                            (3, 24000, "Kumar Agencies", "br-namakkal"), (4, 41000, "Ganga Weaving Mills", "br-perundurai")):
        inv = await new_invoice(InvoiceIn(type="brokerage", customer_name=who, branch_id=br,
                                                  lines=[LineIn(description="Brokerage commission", qty=1, rate=amt)]), acc)
        day = min(_month_shift(t, -m).replace(day=20), t)
        pay = await record_payment(inv["id"], PaymentIn(amount=amt, method="bank_transfer", date=day.isoformat(),
                                                                reference=f"UTR{rnd.randint(100000, 999999)}", idempotency_key=key()), acc)
        await db.invoices.update_one({"id": inv["id"]}, {"$set": {"issue_date": (day - timedelta(days=6)).isoformat(),
                                                                   "due_date": (day + timedelta(days=9)).isoformat()}})
        await backdate(inv["id"], _iso(day, 12))
    # a refund request waiting for approval (raised by the accountant, who cannot approve their own)
    await credit_note(inv2["id"], CreditIn(amount=3000, reason="Discount agreed for early payment"),
                          {**acc, "role": "accountant"})

    # ---------- tasks ----------
    for title, who, days, pr, kind in (("Collect signed authorisation – Duplex villa", ag, 2, "high", "documentation"),
                                       ("Shoot photos: 3 BHK Apartment near Bus Stand", users["marketing"], 1, "medium", "general"),
                                       ("Quarterly inspection – 2 BHK Furnished Apartment", pm, 5, "medium", "inspection"),
                                       ("Call back Sathish Kumar about the sale price", ag, -1, "high", "follow_up"),
                                       ("Renew listing authorisation – Warehouse", bm, 10, "medium", "documentation")):
        await db.tasks.insert_one({"id": new_id(), "title": title, "assigned_to": who["id"], "due_date": (t + timedelta(days=days)).isoformat(),
                                   "priority": pr, "status": "open", "kind": kind, "created_by": bm["id"],
                                   "created_at": now_iso(), "comments": []})

    # ---------- insights ----------
    for title, cat, ago, excerpt, body in POSTS:
        p = await create_post(PostIn(title=title, excerpt=excerpt, body=body, category=cat,
                                                     tags=[cat.replace("_", " ")]), users["marketing"])
        if ago:
            await update_post(p["id"], PostPatch(status="published"), users["director"])
            await db.posts.update_one({"id": p["id"]}, {"$set": {"published_at": _iso(t - timedelta(days=ago), 9),
                                                                 "created_at": _iso(t - timedelta(days=ago + 2), 9)}})
    covers = ["/images/estate.jpg", "/images/interior.jpg", "/images/apartment.jpg", "/images/shed.jpg", None]
    async for i_p in db.posts.find({}, {"_id": 0, "id": 1, "title": 1}):
        idx = next(i for i, x in enumerate(POSTS) if x[0] == i_p["title"])
        await db.posts.update_one({"id": i_p["id"]}, {"$set": {"cover_image": covers[idx]}})

    # an investor-only project update and an article scheduled for later
    p_inv = await create_post(PostIn(
        title="SIPCOT shed: tenant renews for three more years", category="project_update", audience="investors",
        excerpt="The textile unit leasing the SIPCOT shed has signed a three-year renewal with a 5% yearly increase.",
        body="## What changed\n\nThe tenant in the SIPCOT industrial shed has renewed for three more years, with rent going up 5% "
             "each year. The security deposit was topped up to match the new rent.\n\n## What it means for you\n\n"
             "Quarterly payouts continue as before. The new rent applies from next quarter's payout.\n\n"
             "Questions? Call your relationship manager or reply from your dashboard.", tags=["sipcot", "renewal"]), users["marketing"])
    await update_post(p_inv["id"], PostPatch(status="published"), director)
    await db.posts.update_one({"id": p_inv["id"]}, {"$set": {"published_at": _iso(t - timedelta(days=12), 10), "cover_image": "/images/shed.jpg"}})
    p_sch = await create_post(PostIn(
        title="Namakkal property guide: localities, prices and rentals", category="area_guide",
        excerpt="Where people are buying and renting in Namakkal, and what to check before you do.",
        body="## Localities\n\nMohanur Road, Paramathi Road and Trichy Road see the most enquiries for homes and shops.\n\n"
             "## Before you buy\n\nCheck the patta, the encumbrance certificate and the approved plan, and walk the boundaries "
             "with the survey sketch.\n\n## Renting\n\nShops on main roads near the bus stand let quickly when priced right.",
        tags=["namakkal"], cover_image="/images/house.jpg"), users["marketing"])
    await update_post(p_sch["id"], PostPatch(status="scheduled", publish_at=_iso(t + timedelta(days=3), 9)), director)

    await db.campaigns.insert_many([
        {"id": new_id(), "name": "Diwali 2026 – homes", "code": "diwali", "channel": "social", "budget": 15000,
         "start_date": (t - timedelta(days=20)).isoformat(), "created_at": now_iso()},
        {"id": new_id(), "name": "Google Ads – industrial sheds", "code": "gads-sheds", "channel": "search_ads",
         "budget": 25000, "start_date": (t - timedelta(days=45)).isoformat(), "created_at": now_iso()}])
    camp = await db.campaigns.find_one({"code": "gads-sheds"})
    await db.leads.update_one({"id": L[6]["id"]}, {"$set": {"campaign_id": camp["id"]}})
    await db.settings.update_one({"id": "company"}, {"$set": {"testimonials": [
        {"quote": "Sample review: They found a tenant for our flat in two weeks and send a clear statement every month.",
         "name": "Sample owner, Perundurai Road"},
        {"quote": "Sample review: Straightforward about brokerage from the first call. The site visits were well organised.",
         "name": "Sample buyer, Thindal"}]}})
    # ---------- co-investors ----------
    projects = []
    for name, kind, city, loc, prop, br, raise_, mn, irr, yld, months, horizon, status, desc, cover in (
            ("SIPCOT Industrial Shed – Rental Pool", "commercial_lease", "Perundurai", "SIPCOT", props[3], "br-perundurai", 12000000, 1000000,
             11, 8.5, 15, 60, "operating", "Co-ownership of a leased 12,000 sq.ft industrial shed near the SIPCOT Perundurai gate. "
             "Income comes from monthly rent; payouts are made every quarter after maintenance and fees.", "/images/shed.jpg"),
            ("Sathyamangalam Land Bank 2026", "land_bank", "Sathyamangalam", "Mettupalayam Road", None, "br-sathyamangalam", 8000000, 500000,
             14, None, 8, 36, "funded", "Agricultural and residential-conversion land bought in stages along the Mettupalayam road. "
             "Returns come from resale; there are no regular payouts.", "/images/land.jpg"),
            ("Namakkal Retail Units", "commercial_lease", "Namakkal", "Paramathi Road", None, "br-namakkal", 6000000, 500000,
             10, 8, 1, 60, "open", "Two ground-floor shops on Paramathi Road to be bought and let to retail tenants.", "/images/commercial.jpg")):
        pr = await new_project(ProjectIn(name=name, kind=kind, city=city, locality=loc, property_ids=[prop["id"]] if prop else [],
                                                   branch_id=br, target_raise=raise_, min_ticket=mn, target_irr_pct=irr, expected_yield_pct=yld,
                                                   start_date=(_month_shift(t, -months) + timedelta(days=2)).isoformat(), horizon_months=horizon,
                                                   description=desc, cover_image=cover, status=status), director)
        projects.append(pr)
    P1, P2, P3 = projects
    investors = []
    for name, phone, email, kind, city, pan in (("Suresh Palanisamy", "+919000000401", f"investor@{DEMO_DOMAIN}", "individual", "Erode", "4F2K"),
                                                ("Dr. Kavya Raghunathan", "+919000000402", "kavya@example.com", "nri", "Singapore", "8H1M"),
                                                ("Kumaravel HUF", "+919000000403", "kumaravel@example.com", "huf", "Perundurai", "2Q7P")):
        investors.append(await new_investor(InvestorIn(name=name, phone=phone, email=email, kind=kind, city=city, pan_last4=pan,
                                                                 rm_id=director["id"]), director))
    I1, I2, I3 = investors
    invs = {}
    for inv_, prj, amt, months, days, ref in ((I1, P1, 4000000, 15, 5, "NEFT-SP-0001"), (I2, P1, 5000000, 14, 10, "SWIFT-KR-2210"),
                                              (I3, P1, 3000000, 13, 3, "RTGS-KH-1182"), (I1, P2, 2000000, 8, 4, "NEFT-SP-0002"),
                                              (I3, P2, 2500000, 7, 12, "RTGS-KH-1190"), (I2, P2, 1500000, 6, 6, "SWIFT-KR-2291")):
        d_ = (_month_shift(t, -months) + timedelta(days=days)).isoformat()
        m_ = await add_investment(InvestmentIn(investor_id=inv_["id"], project_id=prj["id"], amount=amt, date=d_,
                                                         method="bank_transfer", reference=ref), acc)
        await backdate(m_["id"], _iso(datetime.fromisoformat(d_).date(), 12))
        invs[(inv_["id"], prj["id"])] = m_
    for prj, months, value, method, note in ((P1, 9, 12600000, "valuer", "Annual valuation by an empanelled valuer"),
                                             (P1, 1, 13400000, "valuer", "Valuation after the lease renewal"),
                                             (P2, 2, 6600000, "guideline", "Guideline value plus recent sales nearby")):
        await add_valuation(prj["id"], ValuationIn(date=(_month_shift(t, -months) + timedelta(days=14)).isoformat(), value=value,
                                                             method=method, note=note), director)
    for q in (12, 9, 6, 3):
        d_ = _month_shift(t, -q) + timedelta(days=9)
        period = f"{_month_shift(d_, -3).strftime('%b')}–{_month_shift(d_, -1).strftime('%b %Y')}"
        res = await distribute(P1["id"], DistributeIn(date=d_.isoformat(), kind="rental_income", amount=255000, tds_pct=10,
                                                                period=period, reference=f"NEFT-BATCH-{q:02d}"), acc)
        for r in res["rows"]:
            await backdate(r["id"], _iso(d_, 15))
    for prj, days, title, body in ((P1, 40, "Rent received for the quarter", "All three months' rent was received on time. The payout "
                                                                                "will be made on the 10th."),
                                   (P1, 12, "Tenant renewal signed", "The tenant renewed for three more years with a 5% yearly increase."),
                                   (P2, 25, "Survey and fencing done", "The land was re-surveyed and fenced. Patta transfer for the "
                                                                      "second parcel is in progress.")):
        await db.inv_projects.update_one({"id": prj["id"]}, {"$push": {"updates": {
            "id": new_id(), "title": title, "body": body, "by": director["name"], "at": _iso(t - timedelta(days=days), 11)}}})
    # investor dashboard login for Suresh Palanisamy
    await db.users.update_one({"email": f"investor@{DEMO_DOMAIN}"}, {"$setOnInsert": {
        "id": new_id(), "email": f"investor@{DEMO_DOMAIN}", "name": I1["name"], "role": "investor", "investor_id": I1["id"],
        "active": True, "branch_ids": [], "password_hash": await hash_password(pw), "created_at": _iso(t - timedelta(days=400))}}, upsert=True)
    rep_pdf = make_pdf("Quarterly Project Report – SIPCOT Industrial Shed", company,
                       [("Project", P1["name"]), ("Period", "Last quarter"), ("Occupancy", "100% (one tenant)"),
                        ("Rent collected", "3 of 3 months"), ("Next payout", "10th of next month")],
                       ["Item", "Amount (Rs.)"], [["Rent received", "5,40,000"], ["Maintenance & insurance", "(18,000)"],
                                                  ["Management fee", "(27,000)"], ["Set aside for repairs", "(2,40,000)"],
                                                  ["Paid out to investors", "2,55,000"]], [],
                       "Sample report for the demo. Figures are illustrative.")
    stored = new_id()
    (UPLOAD_DIR / stored).write_bytes(rep_pdf)
    await db.documents.insert_one({"id": new_id(), "stored_name": stored, "size": len(rep_pdf), "content_type": "application/pdf",
                                   "original_name": "Quarterly report – SIPCOT shed.pdf", "entity_type": "inv_project", "entity_id": P1["id"],
                                   "doc_type": "report", "expiry_date": None, "notes": None, "version": 1, "is_latest": True,
                                   "previous_id": None, "public_approved": False, "share_with_investor": True, "uploaded_by": director["id"],
                                   "uploaded_by_name": director["name"], "created_at": _iso(t - timedelta(days=40))})

    # ---------- agreements (stamp-paper layout, Word / PDF) ----------
    await db.settings.update_one({"id": "company"}, {"$set": {"agreement_signatory": director["name"],
                                                              "agreement_signatory_designation": "Managing Director"}})
    clear_settings_cache()

    async def agreement(tpl, etype, eid, who, extra=None, final=False, share=False, estamp=None):
        data, _ = await prefill(tpl, etype, eid, who)
        a = await create_agreement(AgreementIn(template=tpl, entity_type=etype, entity_id=eid, data={**data, **(extra or {})},
                                             estamp_no=estamp, estamp_date=t.isoformat() if estamp else None), who)
        if final:
            await finalise(a["id"], FinaliseIn(share=share), who)
        return a
    await agreement("rental_residential", "lease", ls1["id"], pm, {"lessor_address": "12, Gandhi Street, Erode 638011",
                                                                 "lessee_address": "Flat 3B, Perundurai Road, Erode 638011",
                                                                 "lessee_age": 38, "lessor_age": 52}, final=True, share=True,
                    estamp="IN-TN00000000000000X")
    await agreement("lease_commercial", "lease", ls2["id"], pm, {"lessor_address": "12, Gandhi Street, Erode 638011"})
    await agreement("brokerage_authorisation", "property", props[0]["id"], bm)
    await agreement("investor_coinvestment", "investment", invs[(I1["id"], P1["id"])]["id"], director,
                    {"investor_address": "45, Teachers Colony, Erode 638011"}, final=True, share=True)
    await customers_demo(owners)
    await round5_demo(t, pw, users, owners, props, ls1, ls2, L, pm, v2, key)
    await db.settings.update_one({"id": "company"}, {"$set": {"targets": {"monthly_revenue": {
        "br-erode": 150000, "br-perundurai": 120000, "br-namakkal": 50000, "br-sathyamangalam": 40000, "br-kadambur": 20000}}}})

    # leave a couple of fresh notifications for the director
    await notify([users["director"]["id"], admin["id"]], "Approval needed: commission change",
                 f"Deal {d4['code']}: change the commission to 1.25%", "/erp/approvals", dedupe="seed-ap")
    logger.info("Demo data seeded")


async def round5_demo(t, pw, users, owners, props, ls1, ls2, L, pm, v2, key):
    """Customer sign-ins (tenant, buyer), tenant bills, service tickets, payment details and vault logins."""
    await db.settings.update_one({"id": "company"}, {"$set": {
        "pay_upi_id": "sellandiamman.demo@example", "pay_account_name": "Sellandiamman Estates – Owner Funds A/c",
        "pay_bank_name": "Demo Bank, Erode", "pay_account_no": "000011112222", "pay_ifsc": "DEMO0000001",
        "pay_note": "Sample details for the preview. Pay rent by the 5th; write your lease code in the payment note."}})
    clear_settings_cache()
    l1 = await db.leases.find_one({"id": ls1["id"]}, {"_id": 0})
    tenant = {"id": new_id(), "email": f"tenant@{DEMO_DOMAIN}", "name": l1["tenant_name"], "role": "tenant",
              "customer_id": l1["customer_id"], "active": True, "branch_ids": [], "password_hash": await hash_password(pw),
              "phone": l1["tenant_phone"], "created_at": _iso(t - timedelta(days=50))}
    await db.users.update_one({"email": tenant["email"]}, {"$setOnInsert": tenant}, upsert=True)
    tenant = await db.users.find_one({"email": tenant["email"]}, {"_id": 0, "password_hash": 0})
    await db.customers.update_one({"id": l1["customer_id"]}, {"$set": {"email": f"tenant@{DEMO_DOMAIN}"}})
    buyer_lead = await db.leads.find_one({"id": L[3]["id"]}, {"_id": 0})
    buyer = None
    if buyer_lead and buyer_lead.get("customer_id"):
        buyer = {"id": new_id(), "email": f"buyer@{DEMO_DOMAIN}", "name": buyer_lead["name"], "role": "buyer",
                 "customer_id": buyer_lead["customer_id"], "active": True, "branch_ids": [], "password_hash": await hash_password(pw),
                 "phone": buyer_lead["phone"], "created_at": _iso(t - timedelta(days=20))}
        await db.users.update_one({"email": buyer["email"]}, {"$setOnInsert": buyer}, upsert=True)
        buyer = await db.users.find_one({"email": buyer["email"]}, {"_id": 0, "password_hash": 0})
        for i, p in enumerate((props[7], props[0], props[3])):
            await db.lead_activities.insert_one({"id": new_id(), "lead_id": L[3]["id"], "kind": "shared_listing", "notes": f"Sent them {p.get('listing_id') or p['code']}, {p['title']}",
                                                 "property_id": p["id"], "user_id": users["sales_agent"]["id"], "user_name": users["sales_agent"]["name"],
                                                 "created_at": _iso(t - timedelta(days=12 - i), 11)})
    owner_user = await db.users.find_one({"email": f"owner@{DEMO_DOMAIN}"}, {"_id": 0, "password_hash": 0})

    # ---- bills on the furnished flat (EB by meter, water, association maintenance paid direct) and the showroom
    def m(n):
        return _month_shift(t, n).strftime("%Y-%m")

    async def bill(ls, kind, period, due, paid_on=None, **kw):
        c = await add_charge(ls["id"], ChargeIn(kind=kind, period=period, due_date=due, **kw), pm)
        await db.lease_charges.update_one({"id": c["id"]}, {"$set": {"created_at": _iso(datetime.fromisoformat(due).date() - timedelta(days=10))}})
        if paid_on:
            p, _ = await pay_bill(await db.lease_charges.find_one({"id": c["id"]}, {"_id": 0}), c["amount"], "upi", paid_on, key(), pm,
                                  f"UPI-{len(period)}{c['code'][-3:]}")
            await backdate(p["id"], _iso(datetime.fromisoformat(paid_on).date(), 12))
        return c
    d = lambda n, day: _month_shift(t, n).replace(day=day).isoformat()  # noqa: E731
    paid = lambda n, day: min(_month_shift(t, n).replace(day=day), t).isoformat()  # noqa: E731
    await bill(ls1, "electricity", m(-3), d(-1, 10), paid(-1, 8), period_to=m(-2), consumer_no="04-123-456-789", reading_prev=4521,
               reading_curr=4987, rate=6.5, fixed=120, mode="collect", payee="owner")
    soon = (t + timedelta(days=7)).isoformat()
    eb_now = await bill(ls1, "electricity", m(-1), soon, period_to=m(0), consumer_no="04-123-456-789", reading_prev=4987,
                        reading_curr=5402, rate=6.5, fixed=120, mode="collect", payee="owner")
    await bill(ls1, "water", m(-1), d(-1, 10), paid(-1, 6), amount=300, mode="collect", payee="owner")
    water = await bill(ls1, "water", m(0), soon, amount=300, mode="collect", payee="owner")
    await bill(ls1, "maintenance", m(-1), d(-1, 10), paid(-1, 9), amount=1500, mode="direct", payee="owner",
               label=f"Association maintenance {period_text(m(-1))}", notes="Paid to Green Park Residents' Association")
    await bill(ls1, "maintenance", m(0), soon, amount=1500, mode="direct", payee="owner", label=f"Association maintenance {period_text(m(0))}",
               notes="Pay to Green Park Residents' Association")
    await bill(ls2, "electricity", m(-1), soon, amount=18640, mode="direct", payee="owner", consumer_no="04-778-210-031",
               notes="Commercial LT connection in the tenant's name")
    # the tenant says they paid the water bill; staff will check and confirm
    await db.payment_notices.insert_one({"id": new_id(), "lease_id": ls1["id"], "lease_code": ls1["code"], "property_title": ls1["property_title"],
                                         "tenant_name": ls1["tenant_name"], "user_id": tenant["id"], "kind": "charge", "period": None,
                                         "charge_id": water["id"], "branch_id": ls1.get("branch_id"), "amount": 300,
                                         "parts": [{"kind": "charge", "charge_id": water["id"], "amount": 300, "label": water["label"]}], "date": t.isoformat(), "method": "upi", "reference": "UPI-61884",
                                         "note": "Paid with this month's water", "idempotency_key": key(), "label": water["label"],
                                         "status": "pending", "created_at": _iso(t, 9)})
    await db.lease_charges.update_one({"id": eb_now["id"]}, {"$set": {"notes": "Bi-monthly EB reading taken by the property manager"}})

    # ---- service tickets from each kind of customer
    async def ticket(u, role, cat, title, desc, prio="medium", prop=None, lease=None, days_ago=0, **extra):
        data = {"category": cat, "title": title, "description": desc, "priority": prio, "property_id": prop and prop["id"],
                "lease_id": lease and lease["id"], "customer_id": u.get("customer_id"), "owner_id": u.get("owner_id"),
                "preferred_time": extra.get("preferred_time"), "permission_to_enter": extra.get("permission_to_enter", False)}
        tt = await create_ticket(data, u, role, "portal")
        when = t - timedelta(days=days_ago)
        await db.tickets.update_one({"id": tt["id"]}, {"$set": {"created_at": _iso(when, 9), "last_message_at": _iso(when, 9),
                                                                "messages.0.at": _iso(when, 9),
                                                                "respond_by": due_after(prio, 0, _iso(when, 9)), "due_at": due_after(prio, 1, _iso(when, 9))}})
        return tt
    g = await ticket(tenant, "tenant", "appliance", "Geyser in the main bathroom is not heating",
                     "Since yesterday the geyser trips the MCB when switched on. We have switched it off for now.", "high",
                     props[1], ls1, 2, preferred_time="Weekdays after 6 pm", permission_to_enter=True)
    await staff_update(g["id"], TicketPatch(assigned_to=pm["id"], note="Thanks for switching it off. Sakthi Electricals will visit tomorrow evening."), pm)
    await to_work_order(g["id"], WoIn(vendor_id=v2["id"], quote_amount=1200, charge_to="owner", due_date=(t + timedelta(days=1)).isoformat()), pm)
    h = await ticket(tenant, "tenant", "documents", "Rent receipts for HRA (April to September)",
                     "My office needs rent receipts for April to September with the owner's PAN.", "low", props[1], ls1, 9)
    await staff_update(h["id"], TicketPatch(assigned_to=pm["id"], status="resolved",
                                                  note="All six receipts are under Rent in your portal. The owner's PAN is on the rental agreement in Documents."), pm)
    await my_rate(h["id"], RateIn(stars=5, comment="Quick, thank you"), tenant)
    await ticket(tenant, "tenant", "deep_cleaning", "Deep cleaning before Deepavali",
                 "Kitchen, both bathrooms and the balcony. Happy to pay for it.", "low", props[1], ls1, 0,
                 preferred_time="Saturday morning", permission_to_enter=False)
    if owner_user:
        o = await ticket(owner_user, "owner", "listing", "Rent revision for the showroom next year",
                         "The lease renews in a few months. Please suggest a fair revision for the showroom.", "medium", props[5], None, 4)
        await staff_update(o["id"], TicketPatch(assigned_to=users["branch_manager"]["id"],
                                                      note="We are collecting rents of similar showrooms on Brough Road and will send a note this week."), users["director"])
    if buyer:
        await ticket(buyer, "buyer", "home_loan", "Help with a home loan for the Nasiyanur house",
                     "I am in Dubai until December. Which banks lend to NRIs for this, and what documents do you need?", "medium", props[7], None, 1)

    # ---- password vault (only when VAULT_KEY is set)
    if configured():
        async def login(title, preset, username, password, roles, users_=(), fields=(), totp=None, notes=None, prop=None, days=0, by=None):
            by = by or users["director"]
            iid = new_id()
            pub = [{"label": a, "value": b} for a, b, sec in fields if not sec]
            sec = [{"label": a, "value": b} for a, b, sec_ in fields if sec_]
            pr = PRESET[preset]
            changed = t - timedelta(days=days)
            await db.vault_items.insert_one({
                "id": iid, "title": title, "preset": preset, "category": pr["category"], "url": pr.get("url") or None, "username": username,
                "fields_public": pub, "secret_labels": [x["label"] for x in sec],
                "secret": encrypt(iid, {"password": password, "totp": totp, "notes": notes or "", "fields": sec}),
                "has_password": True, "has_totp": bool(totp), "has_notes": bool(notes), "property_ids": [prop["id"]] if prop else [],
                "share_roles": list(roles), "share_users": [u["id"] for u in users_], "rotate_days": pr.get("rotate_days", 0), "tags": [],
                "password_changed_at": _iso(changed), "created_by": by["id"], "created_by_name": by["name"], "created_at": _iso(changed),
                "updated_at": _iso(changed), "deleted": False})
        await login("Airbnb – Sellandiamman Stays", "airbnb", "stays@demo.sellandiamman.test", "Demo-Airbnb#2026", ["shortstay_ops", "branch_manager"],
                    totp="JBSWY3DPEHPK3PXP", notes="Host account for all short-stay listings. Recovery phone: office mobile.", days=40)
        await login("Booking.com – Riverside Farm Stay", "booking_com", "sellandiamman_rfs", "Demo-Booking#2026", ["shortstay_ops"],
                    fields=[("Property ID", "10458732", False)], prop=props[16], days=200)
        await login("GST portal", "gst", "SELLANDIAMMAN01", "Demo-GST#2026", ["accountant"], fields=[("GSTIN", "33ABCDE1234F1Z5", False)], days=95)
        await login("Hostinger – website server", "hostinger", "it@demo.sellandiamman.test", "Demo-Hostinger#2026", [],
                    notes="VPS srv-demo. Root password is kept separately by the director.", days=20)
        await login("Google Business Profile", "google_business", "marketing@demo.sellandiamman.test", "Demo-Google#2026", ["marketing"],
                    by=users["marketing"], days=60)
        await login("Wi-Fi – Thindal guest house", "wifi", "Sellandiamman-Guest", "thindal2026", ["shortstay_ops", "property_manager"],
                    prop=props[6], by=users["shortstay_ops"], days=10)
        await login("Net banking – Owner Funds A/c", "bank", "SEFUNDS", "Demo-Bank#2026", ["accountant"],
                    fields=[("Corporate ID", "SE0001", False), ("Transaction password", "Demo-Txn#2026", True)], days=120)


async def customers_demo(owners):
    await backfill_customers()
    for o, tags in ((owners[2], ["nri", "priority"]), (owners[3], ["corporate"]), (owners[1], ["owner-portal"])):
        oc = await db.owners.find_one({"id": o["id"]}, {"_id": 0, "customer_id": 1})
        if oc and oc.get("customer_id"):
            await db.customers.update_one({"id": oc["customer_id"]}, {"$addToSet": {"tags": {"$each": tags}}})
    for i in await db.investors.find({}, {"_id": 0, "customer_id": 1, "kind": 1}).to_list(100):
        if i.get("customer_id"):
            await db.customers.update_one({"id": i["customer_id"]}, {"$addToSet": {"tags": {"$each": ["investor"] + (["nri"] if i["kind"] == "nri" else [])}}})
