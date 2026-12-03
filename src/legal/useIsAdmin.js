// Is the person looking at the page the admin? Only used to SHOW the pending marks of the legal texts to the admin; it protects nothing
// (the marks hide data the public could not use anyway) and the real protection of the editor is the server (require_admin).
import { useRoles } from '../roles/rolesContext'

// the server says who the administrator is (GET /me/roles): no address is written in the site
export function useIsAdmin() {
  return useRoles().roles?.is_admin === true
}
