import { apiRequest } from "../api/client.js";
import { clearAccessToken, setAccessToken } from "./session.js";

export async function signInWithPassword({ username, password }) {
  const form = new URLSearchParams({ username, password });
  const token = await apiRequest("/auth/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form,
  });

  setAccessToken(token.access_token);
  try {
    return await apiRequest("/me", {
      headers: { Authorization: `Bearer ${token.access_token}` },
    });
  } catch (error) {
    clearAccessToken();
    throw error;
  }
}
