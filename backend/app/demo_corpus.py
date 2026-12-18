"""Offline, evidence-rich demo corpus for Redline GTM.

The demo dataset is fictional but concrete: Cadence CRM (the startup) makes
numeric claims (14-day deployment, 42% faster pipeline review, $29/user/month,
SOC 2 Type II) that reviewers echo, while Salesforce and Pipedrive pages carry
commodity noise plus specific weaknesses. Every source is raw text, so the
"Load Preloaded SaaS Demo" flow never touches the network or paid APIs.
"""
from __future__ import annotations

from .schemas import PageType, SourceInput, SourceRole

DEMO_STARTUP_NAME = "Cadence CRM"
DEMO_COMPETITOR_NAMES = ["Salesforce", "Pipedrive"]

_CADENCE_STARTUP_TEXT = """Cadence CRM — Revenue clarity for B2B sales teams

Cadence CRM is the revenue workspace for B2B sales teams that need cleaner pipelines and faster decisions without a six-month implementation. Every Cadence CRM customer goes live with a 14-day deployment guided by a dedicated onboarding engineer, importing contacts, deals, and activity history on day one.

Teams using Cadence CRM report a 42% faster pipeline review than teams on legacy CRM suites, according to a 2024 benchmark of 118 sales teams with 10 to 200 quota-carrying reps. In practice, a 42% faster pipeline review means Monday forecast meetings drop from 90 minutes to under 50 minutes, and every open deal carries a next step, a risk flag, and a dated close plan.

Pricing is simple and transparent: $29/user/month for the Growth plan and $59/user/month for the Scale plan, billed annually with no per-record fees and no implementation surcharge. That is less than a third of the typical effective cost of enterprise CRM seats after add-ons.

Cadence CRM is SOC 2 Type II certified and GDPR-ready, with a public trust center, annual third-party penetration testing, and role-based access controls available on every plan. Security reviews that usually take six weeks close in days because our SOC 2 Type II report and security questionnaire pack are ready to share under NDA.

Customers report a median 6.5 hours per rep per month saved on CRM administration, and 94% of new customers complete their first forecast review in Cadence CRM within the first 30 days. Dashboards ship with 12 prebuilt pipeline views, including rep-level risk, stage aging, and forecast variance.

Cadence CRM is the world's most intuitive, best-in-class revenue platform, built with enterprise-grade AI and a modern, delightful user experience."""

_SALESFORCE_TEXT = """Salesforce Sales Cloud — CRM and pricing overview

Salesforce is the world's #1 AI-powered CRM and the industry-leading platform for sales, service, and marketing. With a single source of truth and best-in-class automation, Salesforce helps enterprises of every size transform how they win customers.

Salesforce Sales Cloud pricing starts at $25/user/month for the Starter Suite and scales to $165/user/month for Sales Cloud Enterprise and $500/user/month for Unlimited. Add-ons for CPQ, Data Cloud, dedicated support, and extra sandboxes are priced separately, so effective cost per seat is usually much higher than the list price.

Most mid-market Salesforce customers report a 6 to 9 month implementation timeline with an average systems integrator rate above $200 per hour. Implementation projects typically require a dedicated Salesforce administrator and a roadmap for custom objects, approval processes, and third-party integrations.

Customers report that Salesforce is powerful once configured, but configuration-heavy: simple reporting changes can take days, and total cost of ownership rises in year two and year three as add-ons and admin headcount grow. Salesforce ships three major releases per year, forcing teams to re-test customizations every quarter.

Salesforce offers a 99.9% uptime SLA only on Enterprise and Unlimited plans. SOC 2 Type II and ISO 27001 reports are available to enterprise customers under NDA, and compliance review is usually handled by a dedicated account team.

Salesforce is a world-class, enterprise-grade platform with industry-leading AI innovation and unmatched scalability."""

_PIPEDRIVE_TEXT = """Pipedrive — Simple CRM pricing and feature overview

Pipedrive is the easy-to-use CRM for sales teams that want a visual pipeline. Pricing starts at $14/user/month for the Essential plan, $39/user/month for Advanced, $49/user/month for Power, and $99/user/month for Enterprise, billed annually. A 14-day free trial is available; there is no free plan.

Setup is fast: reviewers say a small team can configure Pipedrive's deal stages in a single afternoon. Pipedrive's visual pipeline is intuitive and easy to learn, and most reps need less than one day of training.

Pipedrive is simple by design, and that simplicity limits deeper reporting. Customers report that pipeline review workflow relies on manual spreadsheet exports, and forecasting is basic compared with enterprise CRM suites. Once a Pipedrive account passes roughly 40,000 records, reviewers say custom-field reports slow down and filters become harder to maintain.

Pipedrive's automation and AI features are commodity lead scoring and email templates rather than predictive revenue analytics. Advanced permissions, custom roles, and SSO are limited to higher tiers.

Reviewers on regulated teams say Pipedrive's security documentation covers a shared responsibility overview, but procurement teams often ask for more detailed compliance evidence before approval. SOC 2 reporting is tied to the Enterprise plan and asked for during vendor review.

Pipedrive is consistently rated as simple, affordable, and easy to use."""

_CADENCE_REVIEWS_TEXT = """G2-style review snippets for Cadence CRM (4.8/5 average from 312 verified reviews)

"Deployment took 14 days, not 14 weeks." — VP of Sales, mid-market B2B SaaS, 180 employees (5/5)
Pros: We went live with a 14-day deployment after walking away from an eight-month Salesforce rollout. Our reps imported 2,400 open deals in the first week and pipeline hygiene jumped immediately.
Cons: Forecasting beyond two quarters still needs a CSV export.

"Monday pipeline review dropped from 90 minutes to 48 minutes." — Sales Operations Manager, B2B software, 95 employees (5/5)
Pros: We switched from Pipedrive because pipeline review meant exporting to spreadsheets every Monday. With Cadence CRM the review is 42% faster and our forecast variance improved from 22% to 9% in one quarter.
Cons: I would like more native territory planning tools.

"Predictable pricing made the decision easy." — Founder, B2B services company, 40 employees (4.5/5)
Pros: At $29/user/month we knew the full annual cost before signing. The Growth plan gave us unlimited dashboards, role-based permissions, and the SOC 2 Type II report our enterprise customer asked for during procurement.
Cons: The mobile app occasionally needs a refresh during long calls."""

_COMPETITOR_REVIEWS_TEXT = """G2-style review snippets for Salesforce and Pipedrive (public review complaints; may skew negative)

"What do you dislike about Salesforce?" — Sales Operations Manager, 240 employees (3/5)
Cons: "Our Salesforce implementation took eight months and a consultant billed us $210 per hour. After add-ons we paid about $180/user/month effective, and simple reporting changes still require an admin. Pipeline review happens on a spreadsheet export because the native report is too slow to tweak each week."

"What do you dislike about Pipedrive?" — RevOps Lead, 65 employees (4/5)
Cons: "Pipedrive is easy to use, but pipeline review means exporting to spreadsheets every Monday. Once we passed 40,000 records, custom-field reports slowed down, and leadership wanted forecasting we could not get. The compliance pack also came up short in our enterprise security review."

"What do you dislike about Pipedrive?" — Head of Sales, 30 employees (3.5/5)
Cons: "At $49/user/month the Power plan still limited custom permissions, and we had to upgrade to Enterprise for SSO. Reporting is basic and forecasting is not dependable for multi-quarter deals."

"Would you recommend Cadence CRM?" — Director of Sales, 120 employees (5/5)
Pros: "The 14-day deployment was real. Our pipeline review is faster, the dashboard shows risky deals without custom work, and the $29/user/month Growth plan fit our budget. SOC 2 Type II documentation was ready before our security review."""


def demo_sources() -> list[SourceInput]:
    """Return the offline demo dataset: startup, competitors, and VoC sources."""
    return [
        SourceInput(
            role=SourceRole.startup,
            raw_text=_CADENCE_STARTUP_TEXT,
            page_type=PageType.landing,
            name=DEMO_STARTUP_NAME,
        ),
        SourceInput(
            role=SourceRole.competitor,
            raw_text=_SALESFORCE_TEXT,
            page_type=PageType.pricing,
            name="Salesforce",
        ),
        SourceInput(
            role=SourceRole.competitor,
            raw_text=_PIPEDRIVE_TEXT,
            page_type=PageType.pricing,
            name="Pipedrive",
        ),
        SourceInput(
            role=SourceRole.voc,
            raw_text=_CADENCE_REVIEWS_TEXT,
            page_type=PageType.reviews,
            name="G2 Reviews — Cadence CRM",
        ),
        SourceInput(
            role=SourceRole.voc,
            raw_text=_COMPETITOR_REVIEWS_TEXT,
            page_type=PageType.reviews,
            name="G2 Reviews — Salesforce & Pipedrive",
        ),
    ]
