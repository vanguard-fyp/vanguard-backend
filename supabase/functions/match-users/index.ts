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

serve(async (req) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }

  try {
    const { user_id, role } = await req.json();
    if (!user_id || !role) {
      return json({ matched: false, error: "user_id and role are required" }, 400);
    }

    const supabase = createClient(
      Deno.env.get("SUPABASE_URL")!,
      Deno.env.get("SUPABASE_SECRET_KEYS")!,
    );

    // Look for an available counterpart with the opposite role.
    const counterpartRole = role === "requester" ? "helper" : "requester";

    const { data: candidates, error: findErr } = await supabase
      .from("user_availability")
      .select("user_id, role, is_available, last_active")
      .eq("role", counterpartRole)
      .eq("is_available", true)
      .neq("user_id", user_id)
      .order("last_active", { ascending: false })
      .limit(1);

    if (findErr) return json({ matched: false, error: findErr.message }, 500);

    if (!candidates || candidates.length === 0) {
      // No one waiting — the client will fall back to the AI assistant.
      return json({ matched: false }, 200);
    }

    const counterpart = candidates[0].user_id as string;
    const requesterId = role === "requester" ? user_id : counterpart;
    const helperId = role === "requester" ? counterpart : user_id;

    const roomId = `room-${Date.now()}`;

    const { data: room, error: roomErr } = await supabase
      .from("voice_rooms")
      .insert({
        room_id: roomId,
        requester_id: requesterId,
        helper_id: helperId,
        requester_uid: 1,
        helper_uid: 2,
        status: "active",
        is_ai: false,
        created_at: new Date().toISOString(),
      })
      .select()
      .single();

    if (roomErr) return json({ matched: false, error: roomErr.message }, 500);

    // Take both parties out of the available pool.
    await supabase
      .from("user_availability")
      .update({ is_available: false })
      .in("user_id", [requesterId, helperId]);

    return json({ matched: true, room }, 200);
  } catch (err) {
    return json({ matched: false, error: String(err) }, 500);
  }
});

function json(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });
}
