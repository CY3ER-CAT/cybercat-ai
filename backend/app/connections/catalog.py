"""Services with an official connector (a remote MCP server). Addresses come from each service's own documentation."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    url: str
    hint: str
    sign_in: str = "page"  # page: authorise in the browser | github: the GitHub command's sign-in | key: paste a key
    key_page: str = ""
    aliases: tuple[str, ...] = ()


CATALOG = {s.id: s for s in [
    Service("github", "GitHub", "https://api.githubcopilot.com/mcp/", "Repositories, issues, pull requests", "github",
            "https://github.com/settings/personal-access-tokens/new", ("git hub",)),
    Service("vercel", "Vercel", "https://mcp.vercel.com", "Projects, deployments, logs"),
    Service("render", "Render", "https://mcp.render.com/mcp", "Services, databases, logs", "key", "https://dashboard.render.com/u/settings#api-keys"),
    Service("netlify", "Netlify", "https://netlify-mcp.netlify.app/mcp", "Sites and deploys"),
    Service("supabase", "Supabase", "https://mcp.supabase.com/mcp", "Databases and projects", aliases=("super base", "supa base")),
    Service("cloudflare", "Cloudflare", "https://mcp.cloudflare.com/mcp", "Workers, storage, DNS", aliases=("cloud flare",)),
    Service("railway", "Railway", "https://mcp.railway.com", "Apps and databases"),
    Service("heroku", "Heroku", "https://mcp.heroku.com/mcp", "Apps, add-ons, logs"),
    Service("digitalocean", "DigitalOcean", "https://apps.mcp.digitalocean.com/mcp", "Apps and servers", aliases=("digital ocean",)),
    Service("neon", "Neon", "https://mcp.neon.tech/mcp", "Postgres databases"),
    Service("prisma", "Prisma", "https://mcp.prisma.io/mcp", "Postgres databases"),
    Service("gitlab", "GitLab", "https://gitlab.com/api/v4/mcp", "Projects, issues, merge requests", aliases=("git lab",)),
    Service("sentry", "Sentry", "https://mcp.sentry.dev/mcp", "Errors in your apps"),
    Service("huggingface", "Hugging Face", "https://huggingface.co/mcp?login", "Models, datasets, papers", aliases=("hugging face",)),
    Service("notion", "Notion", "https://mcp.notion.com/mcp", "Pages and databases"),
    Service("todoist", "Todoist", "https://ai.todoist.net/mcp", "Tasks and projects", aliases=("to doist",)),
    Service("linear", "Linear", "https://mcp.linear.app/mcp", "Issues and projects"),
    Service("atlassian", "Jira and Confluence", "https://mcp.atlassian.com/v1/mcp", "Issues and documents", aliases=("jira", "confluence")),
    Service("clickup", "ClickUp", "https://mcp.clickup.com/mcp", "Tasks and documents", aliases=("click up",)),
    Service("airtable", "Airtable", "https://mcp.airtable.com/mcp", "Tables and records", aliases=("air table",)),
    Service("monday", "monday.com", "https://mcp.monday.com/mcp", "Boards and items", aliases=("monday.com", "monday dot com")),
    Service("canva", "Canva", "https://mcp.canva.com/mcp", "Create and export designs"),
    Service("miro", "Miro", "https://mcp.miro.com/", "Boards"),
    Service("dropbox", "Dropbox", "https://mcp.dropbox.com/mcp", "Files", aliases=("drop box",)),
    Service("webflow", "Webflow", "https://mcp.webflow.com/mcp", "Sites and content"),
    Service("wix", "Wix", "https://mcp.wix.com/mcp", "Sites"),
    Service("stripe", "Stripe", "https://mcp.stripe.com", "Payments and customers"),
    Service("paypal", "PayPal", "https://mcp.paypal.com/mcp", "Invoices and payments", aliases=("pay pal",)),
    Service("zapier", "Zapier", "https://mcp.zapier.com/api/v1/connect", "Actions in thousands of other apps"),
]}


def named(text: str) -> Service | None:
    plain = " ".join(text.lower().split()).strip(" .!?")
    for service in CATALOG.values():
        if plain in {service.id, service.name.lower(), *service.aliases}:
            return service
    return None
