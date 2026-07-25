/**
 * SLATE on Cloudflare — Worker front + Container backend.
 *
 * - Single always-on container instance ("slate-main") running SLATE's
 *   FastAPI server under Litestream (SQLite -> R2 replication).
 * - The Worker is the ONLY route in. It enforces a bearer token
 *   (SLATE_API_TOKEN secret) because SLATE itself has no auth — on Lewis's
 *   box it hides behind 127.0.0.1; here the Worker is the equivalent wall.
 * - A 5-minute cron keeps the container awake (discovery loop must keep
 *   running between HTTP requests) and restarts it after crashes.
 */
import { Container, getContainer } from "@cloudflare/containers";

interface Env {
  SLATE_CONTAINER: DurableObjectNamespace<SlateContainer>;
  // secrets (wrangler secret put ...)
  SLATE_API_TOKEN: string;
  R2_ACCESS_KEY_ID: string;
  R2_SECRET_ACCESS_KEY: string;
  // vars (wrangler.jsonc "vars")
  R2_ENDPOINT: string; // https://<CF_ACCOUNT_ID>.r2.cloudflarestorage.com
  R2_BUCKET: string;   // e.g. "slate-db"
}

const INSTANCE_NAME = "slate-main";

export class SlateContainer extends Container<Env> {
  defaultPort = 8788;
  // Keep-alive cron fires every 5 min; 20m gives ample slack so the
  // container never sleeps as long as crons run. If you WANT scale-to-zero
  // (paused discovery), remove the cron and lower this.
  sleepAfter = "20m";
  // SLATE needs egress for optional LLM calls (Anthropic-protocol endpoint)
  // and any live data fetches; offline SOLUSDT cache works without.
  enableInternet = true;

  constructor(ctx: DurableObjectState<{}>, env: Env) {
    super(ctx, env);
    // R2 credentials are injected at container start — never baked in image.
    this.envVars = {
      SLATE_HOST: "0.0.0.0",
      SLATE_PORT: "8788",
      LITESTREAM_ACCESS_KEY_ID: env.R2_ACCESS_KEY_ID,
      LITESTREAM_SECRET_ACCESS_KEY: env.R2_SECRET_ACCESS_KEY,
      R2_ENDPOINT: env.R2_ENDPOINT,
      R2_BUCKET: env.R2_BUCKET,
      // Optional: set ANTHROPIC_AUTH_TOKEN etc. as extra secrets and pass
      // them through here to enable SLATE's LLM evolution mode. Without it,
      // SLATE falls back to its offline MockLLMClient (verified).
    };
  }

  override onStart() {
    console.log("SLATE container started");
  }
  override onStop(params: unknown) {
    console.log("SLATE container stopped:", JSON.stringify(params));
  }
  override onError(error: unknown) {
    console.error("SLATE container error:", error);
  }
}

function unauthorized(): Response {
  return new Response(JSON.stringify({ error: "unauthorized" }), {
    status: 401,
    headers: { "content-type": "application/json" },
  });
}

function checkAuth(request: Request, env: Env): boolean {
  const header = request.headers.get("authorization") ?? "";
  return (
    env.SLATE_API_TOKEN.length > 0 &&
    header === `Bearer ${env.SLATE_API_TOKEN}`
  );
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);

    // Unauthenticated liveness probe for the WORKER only (does not touch
    // the container, so it cannot be used to keep it awake or run up CPU).
    if (url.pathname === "/__up") {
      return new Response("ok", { status: 200 });
    }

    if (!checkAuth(request, env)) return unauthorized();

    // Everything else proxies straight to SLATE's FastAPI on port 8788.
    const container = getContainer(env.SLATE_CONTAINER, INSTANCE_NAME);
    return await container.fetch(request);
  },

  // Keep-alive + crash-recovery: ping SLATE's health endpoint. Any fetch
  // renews the activity timeout and starts the container if it is down.
  async scheduled(_controller: ScheduledController, env: Env): Promise<void> {
    const container = getContainer(env.SLATE_CONTAINER, INSTANCE_NAME);
    try {
      const res = await container.fetch(
        new Request("http://slate/health", { method: "GET" }),
      );
      console.log(`keep-alive ping: ${res.status}`);
    } catch (err) {
      console.error("keep-alive ping failed:", err);
    }
  },
} satisfies ExportedHandler<Env>;
