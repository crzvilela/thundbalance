export const API_URL = import.meta.env.VITE_API_URL || "https://thundbalance.onrender.com";
// No address is written in the code: the SERVER says who the administrator is (GET /me/roles). VITE_ADMIN_EMAIL, if a build sets it, is
// only a fallback for the moment before that answer arrives.
export const ADMIN_EMAIL = (import.meta.env.VITE_ADMIN_EMAIL || "").trim().toLowerCase();
