import axios from "axios";
export const api = axios.create({ baseURL: import.meta.env.VITE_API_URL || "http://localhost:8000" });
export function setToken(tok: string|null){
  if (tok) api.defaults.headers.common['Authorization'] = `Bearer ${tok}`;
  else delete api.defaults.headers.common['Authorization'];
}
