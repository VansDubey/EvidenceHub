/** Render protected UI only when the current role matches. */
export function RoleGate({ userRole, requiredRole = "approver", children, fallback = null }) {
  return userRole === requiredRole ? children : fallback;
}
