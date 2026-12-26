"""Every part of the API, in the order requests are matched."""
from app.ai import server as ai_server
from app.api import auth
from app.api.portal import buyer, investor, owner, requests, tenant
from app.api.portal import documents as portal_documents
from app.api.public import enquiries, files, listings, seo, share, stays
from app.api.public import site as public_site
from app.api.staff import (
                           agreements,
                           ai_agents,
                           approvals,
                           bills,
                           bookings,
                           branches,
                           calendar,
                           campaigns,
                           ceo,
                           channels,
                           customers,
                           dashboard,
                           deals,
                           documents,
                           finance,
                           investors,
                           leads,
                           leases,
                           maintenance,
                           notifications,
                           owners,
                           posts,
                           properties,
                           reports,
                           settings,
                           site,
                           statements,
                           tasks,
                           team,
                           tickets,
                           users,
                           vault,
                           visits,
)

MODULES = [
    auth,
    # website
    public_site, listings, enquiries, stays, files, share, seo,
    # staff
    dashboard, ceo, calendar, tasks, approvals, notifications,
    leads, visits, customers, properties, owners, deals, agreements,
    leases, bills, statements, tickets, maintenance, bookings, channels, documents,
    finance, investors, reports,
    site, posts, campaigns, branches, team, users, vault, ai_agents, settings,
    # customers
    owner, tenant, buyer, investor, requests, portal_documents,
    # AI apps
    ai_server,
]
ROUTERS = [m.router for m in MODULES]
