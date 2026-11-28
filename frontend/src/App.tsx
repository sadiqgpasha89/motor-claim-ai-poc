import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Shell from "./components/Shell";
import { Spinner } from "./components/ui";
import Approvals from "./pages/Approvals";
import AuditTrail from "./pages/AuditTrail";
import ClaimDetail from "./pages/ClaimDetail";
import Claims from "./pages/Claims";
import Dashboard from "./pages/Dashboard";
import Library from "./pages/Library";
import Login from "./pages/Login";
import NewClaim from "./pages/NewClaim";
import Payments from "./pages/Payments";
import Tasks from "./pages/Tasks";

const CUSTOMER = new Set(["policyholder", "garage"]);

export default function App() {
  const { user, loading } = useAuth();
  if (loading) return <Spinner />;
  if (!user) return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  );
  return (
    <Routes>
      <Route path="/login" element={<Navigate to="/" replace />} />
      <Route element={<Shell />}>
        <Route index element={CUSTOMER.has(user.role) ? <Navigate to="/claims" replace /> : <Dashboard />} />
        <Route path="claims" element={<Claims />} />
        <Route path="claims/new" element={<NewClaim />} />
        <Route path="claims/:id" element={<ClaimDetail />} />
        <Route path="library" element={CUSTOMER.has(user.role) ? <Navigate to="/claims" replace /> : <Library />} />
        <Route path="tasks" element={<Tasks />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="payments" element={<Payments />} />
        <Route path="audit" element={<AuditTrail />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
