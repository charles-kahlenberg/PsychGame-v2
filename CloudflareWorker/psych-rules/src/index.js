// Cloudflare Worker: generates Brainy's greeting for the Rules screen.
// The Unity WebGL build POSTs here instead of calling OpenAI directly, so the
// OpenAI key stays server-side (wrangler secret OPENAI_API_KEY). The prompt
// lives here too, so this endpoint can't be used as a general OpenAI proxy.

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Accept",
};

// Same Brainy voice as the introduction/hints/grading workers.
const SYSTEM_PROMPT =
  "You are Brainy, a friendly NPC in a psychology card game. " +
  "Keep it upbeat and simple.";

const PROMPT =
  "Introduce yourself as Brainy, the friendly psychology helper trapped in a jar. " +
  "Speak in first person, like 'Hi! I’m Brainy…'. Be cheerful and helpful, and say that you’ll guide the player in this psychology game.";

function jsonResponse(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
  });
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }
    if (request.method !== "POST") {
      return jsonResponse({ error: "Method not allowed" }, 405);
    }
    if (!env.OPENAI_API_KEY) {
      return jsonResponse({ error: "Server is missing OPENAI_API_KEY" }, 500);
    }

    try {
      const upstream = await fetch("https://api.openai.com/v1/chat/completions", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${env.OPENAI_API_KEY}`,
        },
        body: JSON.stringify({
          model: "gpt-4.1-mini",
          temperature: 0.7,
          messages: [
            { role: "system", content: SYSTEM_PROMPT },
            { role: "user", content: PROMPT },
          ],
          max_tokens: 100,
        }),
      });

      if (!upstream.ok) {
        // Log OpenAI's error server-side only; the client just falls back to its default line.
        console.error("OpenAI call failed:", upstream.status, await upstream.text());
        return jsonResponse({ error: "OpenAI error", details: `status ${upstream.status}` }, 500);
      }

      const data = await upstream.json();
      const intro = data?.choices?.[0]?.message?.content?.trim() || "";
      return jsonResponse({ intro });
    } catch (e) {
      return jsonResponse({ error: "Worker exception", details: String(e) }, 500);
    }
  },
};
