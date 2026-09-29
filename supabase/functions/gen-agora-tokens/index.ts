// Supabase Edge Function: gen-agora-tokens
// Generates an Agora RTC token for a given channel + uid.
//
// Deploy:
//   supabase functions deploy gen-agora-tokens --no-verify-jwt
// Required secrets (set once):
//   supabase secrets set AGORA_APP_ID=<your app id>
//   supabase secrets set AGORA_APP_CERTIFICATE=<your app certificate>
//
// NOTE: The Agora App ID is the same value the mobile app uses as
// FLUTTER_AGORA_APP_ID. The App Certificate is found in the Agora Console
// under Project > Config > Primary Certificate. If the certificate is not set,
// the function returns a null token so the app can still join a
// certificate-less (testing) Agora project.

import { serve } from "https://deno.land/std@0.177.0/http/server.ts";
import { RtcTokenBuilder, RtcRole } from "https://esm.sh/agora-token@2.0.5";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers":
    "authorization, x-client-info, apikey, content-type",
};

serve(async (req) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }

  try {
    const { channelName, uid } = await req.json();
    if (!channelName) {
      return json({ error: "channelName is required" }, 400);
    }

    const appId = Deno.env.get("AGORA_APP_ID") ?? "";
    const appCertificate = Deno.env.get("AGORA_APP_CERTIFICATE") ?? "";

    if (!appId) {
      return json({ error: "AGORA_APP_ID secret is not configured" }, 500);
    }

    // Certificate-less projects don't need a token.
    if (!appCertificate) {
      return json({ token: null, appId, uid: uid ?? 0 }, 200);
    }

    const numericUid = typeof uid === "number" ? uid : Number(uid) || 0;
    const expireSeconds = 3600; // 1 hour
    const now = Math.floor(Date.now() / 1000);
    const privilegeExpire = now + expireSeconds;

    const token = RtcTokenBuilder.buildTokenWithUid(
      appId,
      appCertificate,
      channelName,
      numericUid,
      RtcRole.PUBLISHER,
      privilegeExpire,
      privilegeExpire,
    );

    return json({ token, appId, uid: numericUid }, 200);
  } catch (err) {
    return json({ error: String(err) }, 500);
  }
});

function json(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });
}
