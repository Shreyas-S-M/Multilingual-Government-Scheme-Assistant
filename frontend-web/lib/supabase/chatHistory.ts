import type { SupabaseClient } from "@supabase/supabase-js";
import type { ChatMessage, ChatResponse, ChatSessionSummary, Language, Profile } from "@/lib/types";

export function buildChatTitle(firstMessage: string): string {
  const cleaned = firstMessage.trim().replace(/\s+/g, " ");
  if (!cleaned) return "New Chat";
  return cleaned.length > 55 ? `${cleaned.slice(0, 52)}...` : cleaned;
}

export async function listUserChatSessions(
  supabase: SupabaseClient,
  userId: string
): Promise<ChatSessionSummary[]> {
  const { data, error } = await supabase
    .from("chat_sessions")
    .select("id, title, language, backend_conversation_id, profile_snapshot, created_at, updated_at")
    .eq("user_id", userId)
    .order("updated_at", { ascending: false })
    .limit(50);

  if (error || !data) {
    return [];
  }

  return data.map((row: any) => ({
    id: row.id,
    title: row.title || "New Chat",
    language: (row.language as Language) || "en",
    backend_conversation_id: row.backend_conversation_id ?? null,
    profile_snapshot: (row.profile_snapshot as Profile) ?? {},
    created_at: row.created_at,
    updated_at: row.updated_at,
  }));
}

export async function createChatSession(
  supabase: SupabaseClient,
  params: {
    userId: string;
    title: string;
    language: Language;
    backendConversationId: string | null;
    profileSnapshot: Profile;
  }
): Promise<ChatSessionSummary | null> {
  const { data, error } = await supabase
    .from("chat_sessions")
    .insert({
      user_id: params.userId,
      title: params.title,
      language: params.language,
      backend_conversation_id: params.backendConversationId,
      profile_snapshot: params.profileSnapshot ?? {},
    })
    .select("id, title, language, backend_conversation_id, profile_snapshot, created_at, updated_at")
    .single();

  if (error || !data) {
    return null;
  }

  return {
    id: data.id,
    title: data.title,
    language: (data.language as Language) || "en",
    backend_conversation_id: data.backend_conversation_id ?? null,
    profile_snapshot: (data.profile_snapshot as Profile) ?? {},
    created_at: data.created_at,
    updated_at: data.updated_at,
  };
}

export async function loadChatMessages(
  supabase: SupabaseClient,
  sessionId: string,
  userId: string
): Promise<ChatMessage[]> {
  const { data, error } = await supabase
    .from("chat_messages")
    .select("id, role, content, response_payload")
    .eq("session_id", sessionId)
    .eq("user_id", userId)
    .order("created_at", { ascending: true });

  if (error || !data) {
    return [];
  }

  return data.map((row: any) => ({
    id: row.id,
    role: row.role === "user" ? "user" : "assistant",
    text: row.content ?? "",
    response: (row.response_payload as ChatResponse) ?? undefined,
  }));
}

export async function appendChatTurn(
  supabase: SupabaseClient,
  params: {
    sessionId: string;
    userId: string;
    userText: string;
    assistantText: string;
    responsePayload?: ChatResponse;
    profileSnapshot: Profile;
    backendConversationId: string | null;
    language: Language;
  }
): Promise<void> {
  const { error: msgError } = await supabase.from("chat_messages").insert([
    {
      session_id: params.sessionId,
      user_id: params.userId,
      role: "user",
      content: params.userText,
      response_payload: null,
    },
    {
      session_id: params.sessionId,
      user_id: params.userId,
      role: "assistant",
      content: params.assistantText,
      response_payload: params.responsePayload ?? null,
    },
  ]);

  if (msgError) {
    return;
  }

  await supabase
    .from("chat_sessions")
    .update({
      profile_snapshot: params.profileSnapshot ?? {},
      backend_conversation_id: params.backendConversationId,
      language: params.language,
      updated_at: new Date().toISOString(),
    })
    .eq("id", params.sessionId)
    .eq("user_id", params.userId);
}

export async function deleteChatSession(
  supabase: SupabaseClient,
  sessionId: string,
  userId: string
): Promise<boolean> {
  const { error } = await supabase
    .from("chat_sessions")
    .delete()
    .eq("id", sessionId)
    .eq("user_id", userId);

  return !error;
}

export async function renameChatSession(
  supabase: SupabaseClient,
  sessionId: string,
  userId: string,
  newTitle: string
): Promise<string | null> {
  const cleaned = newTitle.trim().replace(/\s+/g, " ");
  if (!cleaned) return null;

  const finalTitle = cleaned.length > 80 ? `${cleaned.slice(0, 77)}...` : cleaned;
  const { error } = await supabase
    .from("chat_sessions")
    .update({
      title: finalTitle,
      updated_at: new Date().toISOString(),
    })
    .eq("id", sessionId)
    .eq("user_id", userId);

  return error ? null : finalTitle;
}

