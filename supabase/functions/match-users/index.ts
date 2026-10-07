// Supabase Edge Function: match-users
// Pairs a "requester" with an available "helper" (or vice versa) into a
// voice_rooms row using an atomic Postgres function (match_users_atomic) that
// holds a FOR UPDATE SKIP LOCKED lock, preventing the double-match race
// condition.  If no counterpart is available it returns { matched: false } so
// the mobile app's AI-fallback timer can take over.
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
// Helpers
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
    console.log(
      `[match-users] Fetching Agora token — channel=${channelName} uid=${uid}`,
    );
    const { data, error } = await supabase.functions.invoke(
      "gen-agora-tokens",
      { body: { channelName, uid } },
    );
    if (error) {
      console.error(
        `[match-users] gen-agora-tokens error for uid=${uid}:`,
        JSON.stringify(error),
      );
      return null;
    }
    if (!data?.token) {
      console.warn(
        `[match-users] gen-agora-tokens returned no token for uid=${uid}. data=`,
        JSON.stringify(data),
      );
      return null;
    }
    console.log(`[match-users] Agora token OK for uid=${uid}`);
    return data.token as string;
  } catch (e) {
    console.error(
      `[match-users] fetchAgoraToken threw for uid=${uid}:`,
      String(e),
    );
    return null;
  }
}

// ---------------------------------------------------------------------------
// Main handler
// ---------------------------------------------------------------------------

serve(async (req) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }

  try {
    const { user_id, role } = await req.json();
    console.log(
      `[match-users] Request received — user_id=${user_id} role=${role}`,
    );

    if (!user_id || !role) {
      console.warn("[match-users] Missing user_id or role");
      return json(
        { matched: false, error: "user_id and role are required" },
        400,
      );
    }

    if (role !== "requester" && role !== "helper") {
      console.warn(`[match-users] Invalid role: ${role}`);
      return json(
        { matched: false, error: 'role must be "requester" or "helper"' },
        400,
      );
    }

    const supabase = createClient(
      Deno.env.get("SUPABASE_URL")!,
      Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ||
        Deno.env.get("SUPABASE_SECRET_KEYS") ||
        Deno.env.get("SUPABASE_ANON_KEY")!,
    );
    console.log(
      `[match-users] Supabase client created. URL=${Deno.env.get("SUPABASE_URL")}`,
    );

    // -----------------------------------------------------------------------
    // Pre-generate UIDs and room_id so the atomic Postgres function can insert
    // them in a single transaction (no round-trip for token generation inside
    // the transaction, which would hold locks too long).
    // -----------------------------------------------------------------------
    let requesterUid = generateUid();
    let helperUid = generateUid();
    while (helperUid === requesterUid) helperUid = generateUid();

    const roomId = `room-${Date.now()}-${crypto.randomUUID().slice(0, 8)}`;
    console.log(
      `[match-users] Pre-generated roomId=${roomId} requesterUid=${requesterUid} helperUid=${helperUid}`,
    );

    // -----------------------------------------------------------------------
    // Call the atomic Postgres function — this does SELECT FOR UPDATE SKIP
    // LOCKED + INSERT voice_rooms + UPDATE user_availability in one tx,
    // eliminating the double-match race condition.
    // -----------------------------------------------------------------------
    console.log("[match-users] Calling match_users_atomic RPC...");
    const { data: rpcResult, error: rpcErr } = await supabase.rpc(
      "match_users_atomic",
      {
        p_user_id: user_id,
        p_role: role,
        p_requester_uid: requesterUid,
        p_helper_uid: helperUid,
        p_room_id: roomId,
      },
    );

    if (rpcErr) {
      console.error(
        "[match-users] match_users_atomic RPC error:",
        JSON.stringify(rpcErr),
      );
      return json({ matched: false, error: rpcErr.message }, 500);
    }

    console.log(
      "[match-users] match_users_atomic result:",
      JSON.stringify(rpcResult),
    );

    if (!rpcResult?.matched) {
      // No counterpart available — client AI-fallback timer will take over.
      console.log(
        "[match-users] No counterpart available — returning matched:false",
      );
      return json({ matched: false }, 200);
    }

    const room = rpcResult.room;
    const requesterId: string = rpcResult.requester_id;
    const helperId: string = rpcResult.helper_id;
    console.log(
      `[match-users] Matched — requesterId=${requesterId} helperId=${helperId} roomId=${roomId}`,
    );

    // -----------------------------------------------------------------------
    // Fetch Agora tokens for both participants AFTER the transaction commits so
    // we don't hold DB locks during the HTTP call to gen-agora-tokens.
    // -----------------------------------------------------------------------
    const [requesterToken, helperToken] = await Promise.all([
      fetchAgoraToken(supabase, roomId, requesterUid),
      fetchAgoraToken(supabase, roomId, helperUid),
    ]);
    console.log(
      `[match-users] Tokens — requesterToken=${requesterToken ? "ok" : "null"} helperToken=${helperToken ? "ok" : "null"}`,
    );

    // Return the room + BOTH tokens.
    // • The HTTP response goes back to the caller (requester or helper).
    // • The counterpart receives the INSERT via Supabase Realtime, but their
    //   token is NOT in the realtime payload — MatchingService must call
    //   gen-agora-tokens for the counterpart side (see matching_service.dart).
    //   We embed both tokens here so the caller can pass their own token
    //   directly without a second round-trip.
    console.log("[match-users] Success — returning matched:true");
    return json(
      {
        matched: true,
        room,
        requesterToken,
        helperToken,
        // Caller-role convenience field so MatchingService can pick the right token.
        callerRole: role,
      },
      200,
    );
  } catch (err) {
    console.error("[match-users] Unhandled exception:", String(err));
    return json({ matched: false, error: String(err) }, 500);
  }
});
