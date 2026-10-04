// Supabase Edge Function: match-users
// Pairs a "requester" with an available "helper" (or vice versa) into a
// voice_rooms row. If no counterpart is available it returns
// { matched: false } so the mobile app's AI-fallback timer can take over.
//
// Deploy:
//   supabase functions deploy match-users --no-verify-jwt
// Uses the built-in SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY secrets (provided
// automatically by the platform) to read/write with elevated privileges.

import { serve } from "https://deno.land/std@0.177.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers":
    "authorization, x-client-info, apikey, content-type",
};

// ---------------------------------------------------------------------------
// Helpers (defined before serve() so they're available for all early-returns)
// ---------------------------------------------------------------------------

function json(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });
}

/** Generate a unique positive Agora UID (1 – 2^31-1). */
function generateUid(): number {
  return Math.floor(Math.random() * 2_147_483_647) + 1;
}

/** Fetch an Agora RTC token from the gen-agora-tokens edge function.
 *  Returns null if unavailable or if the project is token-less. */
async function fetchAgoraToken(
  supabase: ReturnType<typeof createClient>,
  channelName: string,
  uid: number,
): Promise<string | null> {
  try {
    console.log(`[match-users] Fetching Agora token — channel=${channelName} uid=${uid}`);
    const { data, error } = await supabase.functions.invoke("gen-agora-tokens", {
      body: { channelName, uid },
    });
    if (error) {
      console.error(`[match-users] gen-agora-tokens error for uid=${uid}:`, JSON.stringify(error));
      return null;
    }
    if (!data?.token) {
      console.warn(`[match-users] gen-agora-tokens returned no token for uid=${uid}. data=`, JSON.stringify(data));
      return null;
    }
    console.log(`[match-users] Agora token OK for uid=${uid}`);
    return data.token as string;
  } catch (e) {
    console.error(`[match-users] fetchAgoraToken threw for uid=${uid}:`, String(e));
    return null;
  }
}

serve(async (req) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }

  try {
    const { user_id, role } = await req.json();
    console.log(`[match-users] Request received — user_id=${user_id} role=${role}`);

    if (!user_id || !role) {
      console.warn("[match-users] Missing user_id or role");
      return json({ matched: false, error: "user_id and role are required" }, 400);
    }

    const supabase = createClient(
      Deno.env.get("SUPABASE_URL")!,
      Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ||
        Deno.env.get("SUPABASE_SECRET_KEYS") ||
        Deno.env.get("SUPABASE_ANON_KEY")!,
    );
    console.log(`[match-users] Supabase client created. URL=${Deno.env.get("SUPABASE_URL")}`);

    // Look for an available counterpart with the opposite role.
    const counterpartRole = role === "requester" ? "helper" : "requester";
    console.log(`[match-users] Searching user_availability for counterpartRole=${counterpartRole}`);

    const { data: candidates, error: findErr } = await supabase
      .from("user_availability")
      .select("user_id, role, is_available, last_active")
      .eq("role", counterpartRole)
      .eq("is_available", true)
      .neq("user_id", user_id)
      .order("last_active", { ascending: false })
      .limit(1);

    if (findErr) {
      console.error("[match-users] user_availability query error:", JSON.stringify(findErr));
      return json({ matched: false, error: findErr.message }, 500);
    }

    console.log(`[match-users] Candidates found: ${candidates?.length ?? 0}`, JSON.stringify(candidates));

    if (!candidates || candidates.length === 0) {
      // No one waiting — the client will fall back to the AI assistant.
      console.log("[match-users] No counterpart available — returning matched:false");
      return json({ matched: false }, 200);
    }

    const counterpart = candidates[0].user_id as string;
    const requesterId = role === "requester" ? user_id : counterpart;
    const helperId = role === "requester" ? counterpart : user_id;
    console.log(`[match-users] Matched — requesterId=${requesterId} helperId=${helperId}`);

    // Collision-resistant channel name.
    const roomId = `room-${Date.now()}-${crypto.randomUUID().slice(0, 8)}`;
    console.log(`[match-users] Generated roomId=${roomId}`);

    // Assign unique Agora UIDs (must be distinct per channel).
    let requesterUid = generateUid();
    let helperUid = generateUid();
    while (helperUid === requesterUid) helperUid = generateUid();
    console.log(`[match-users] UIDs — requesterAgoraUid=${requesterUid} helperAgoraUid=${helperUid}`);

    // Fetch Agora tokens for both participants (null = token-less project).
    const [requesterToken, helperToken] = await Promise.all([
      fetchAgoraToken(supabase, roomId, requesterUid),
      fetchAgoraToken(supabase, roomId, helperUid),
    ]);
    console.log(`[match-users] Tokens — requesterToken=${requesterToken ? "ok" : "null"} helperToken=${helperToken ? "ok" : "null"}`);

    console.log("[match-users] Inserting voice_rooms row...");
    const { data: room, error: roomErr } = await supabase
      .from("voice_rooms")
      .insert({
        room_id: roomId,
        requester_id: requesterId,
        helper_id: helperId,
        requester_agora_uid: requesterUid,
        helper_agora_uid: helperUid,
        status: "active",
        is_ai: false,
        // agora_token does not exist in refine-schema — tokens are returned
        // in the response body and fetched by the client via gen-agora-tokens.
        created_at: new Date().toISOString(),
      })
      .select()
      .single();

    if (roomErr) {
      console.error("[match-users] voice_rooms insert error:", JSON.stringify(roomErr));
      return json({ matched: false, error: roomErr.message }, 500);
    }
    console.log("[match-users] voice_rooms row created:", JSON.stringify(room));

    // Take both parties out of the available pool.
    const { error: availErr } = await supabase
      .from("user_availability")
      .update({ is_available: false })
      .in("user_id", [requesterId, helperId]);
    if (availErr) {
      console.warn("[match-users] Failed to mark users unavailable:", JSON.stringify(availErr));
    } else {
      console.log("[match-users] Marked both users unavailable.");
    }

    // Return the room + helper's token so the helper can join without
    // an extra round-trip to gen-agora-tokens.
    console.log("[match-users] Success — returning matched:true");
    return json({ matched: true, room, helperToken }, 200);
  } catch (err) {
    console.error("[match-users] Unhandled exception:", String(err));
    return json({ matched: false, error: String(err) }, 500);
  }
});

// json() helper has been moved above serve() — see top of file.
