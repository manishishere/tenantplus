import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { lazy, Suspense } from 'react';
import { ThemeProvider } from './context/ThemeContext';
import ProtectedRoute from './components/ProtectedRoute';
import LandingPage from './pages/Public/LandingPage';
import ErrorBoundary from './components/ErrorBoundary';
const Login = lazy(() => import('./pages/Auth/Login'));
const Register = lazy(() => import('./pages/Auth/Register'));
const VerifyEmail = lazy(() => import('./pages/Auth/VerifyEmail'));
const DashboardLayout = lazy(() => import('./components/Layout/DashboardLayout'));
const Properties = lazy(() => import('./pages/Dashboard/Properties'));
const DashboardOverview = lazy(() => import('./pages/Dashboard/DashboardOverview'));
const AgreementsList = lazy(() => import('./pages/Dashboard/AgreementsList'));
const ApplicationsList = lazy(() => import('./pages/Dashboard/ApplicationsList'));
const EsewaVerify = lazy(() => import('./pages/Payment/EsewaVerify'));
const EsewaFailure = lazy(() => import('./pages/Payment/EsewaFailure'));
const InspectionChecklist = lazy(() => import('./pages/Dashboard/InspectionChecklist'));
const Maintenance = lazy(() => import('./pages/Dashboard/Maintenance'));
const Utilities = lazy(() => import('./pages/Dashboard/Utilities'));
const Settings = lazy(() => import('./pages/Dashboard/Settings'));
const ChatHub = lazy(() => import('./pages/Dashboard/ChatHub'));
const AiRightsChatbot = lazy(() => import('./components/AiRightsChatbot'));

function App() {
  return (
    <ThemeProvider>
      <ErrorBoundary>
        <BrowserRouter>
          <Suspense fallback={<p className="page-loading" role="status">Loading…</p>}>
          <Routes>
            {/* Public Landing Page */}
            <Route path="/" element={<LandingPage />} />
            
            {/* Auth Routes */}
            <Route path="/login" element={<Login />} />
            <Route path="/register" element={<Register />} />
            
            <Route 
              path="/verify-email" 
              element={
                <ProtectedRoute>
                  <VerifyEmail />
                </ProtectedRoute>
              } 
            />

            {/* eSewa Payment Redirect Landings */}
            <Route 
              path="/payment/esewa/verify" 
              element={
                <ProtectedRoute>
                  <EsewaVerify />
                </ProtectedRoute>
              } 
            />
            <Route 
              path="/payment/esewa/failure" 
              element={
                <ProtectedRoute>
                  <EsewaFailure />
                </ProtectedRoute>
              } 
            />

            {/* Dashboard Routes */}
            <Route 
              path="/dashboard" 
              element={
                <ProtectedRoute>
                  <ErrorBoundary>
                    <DashboardLayout />
                  </ErrorBoundary>
                </ProtectedRoute>
              }
            >
              {/* Default dashboard route points to DashboardOverview dispatcher */}
              <Route index element={<ErrorBoundary><DashboardOverview /></ErrorBoundary>} />
              
              <Route path="properties" element={<ErrorBoundary><Properties /></ErrorBoundary>} />
              
              <Route path="applications" element={<ErrorBoundary><ApplicationsList /></ErrorBoundary>} />
              
              <Route path="agreements" element={<ErrorBoundary><AgreementsList /></ErrorBoundary>} />
              
              <Route path="inspection" element={<ErrorBoundary><InspectionChecklist /></ErrorBoundary>} />
              
              <Route path="maintenance" element={<ErrorBoundary><Maintenance /></ErrorBoundary>} />
              <Route path="utilities" element={<ErrorBoundary><Utilities /></ErrorBoundary>} />
              <Route path="chat" element={<ErrorBoundary><ChatHub /></ErrorBoundary>} />
              <Route path="settings" element={<ErrorBoundary><Settings /></ErrorBoundary>} />
            </Route>
            
            {/* Catch-all */}
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
          
          </Suspense>
          <Suspense fallback={null}><AiRightsChatbot /></Suspense>
        </BrowserRouter>
      </ErrorBoundary>
    </ThemeProvider>
  );
}

export default App;
