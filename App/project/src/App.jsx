import { Component, lazy, Suspense, useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { AuthProvider } from "./lib/auth";
import Header from "./components/Header";
import Footer from "./components/Footer";
import Home from "./pages/Home";
import { askPath, modeFromOldAddress } from "./lib/modes";

const Chat = lazy(() => import("./pages/Chat"));
const Library = lazy(() => import("./pages/Library"));
const Act = lazy(() => import("./pages/Act"));
const Section = lazy(() => import("./pages/Section"));
const Changes = lazy(() => import("./pages/Changes"));
const About = lazy(() => import("./pages/About"));
const Contact = lazy(() => import("./pages/Contact"));
const Login = lazy(() => import("./pages/Login"));
const Signup = lazy(() => import("./pages/Signup"));
const ResetPassword = lazy(() => import("./pages/ResetPassword"));

const Message = ({ title, children }) => (
  <main id="main" className="page page--narrow">
    <h1>{title}</h1>
    {children}
  </main>
);

// Keeps a rendering error in one page from blanking the whole site.
class ErrorBoundary extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error) {
    console.error("Page failed to render:", error);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <Message title="This page could not be shown">
        <p>
          Reload the page. If it happens again, <a href="/contact">tell us what you were doing</a>.
        </p>
      </Message>
    );
  }
}

const OldChat = () => <Navigate to={askPath(modeFromOldAddress(useParams().name ?? ""))} replace />;

const Pages = () => {
  const { pathname, hash } = useLocation();
  const isChat = pathname.startsWith("/ask");

  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
    else window.scrollTo(0, 0);
  }, [pathname, hash]);

  return (
    <div className={isChat ? "shell shell--chat" : "shell"}>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <Header onCloth={pathname === "/"} />
      <ErrorBoundary key={isChat ? "/ask" : pathname}>
        <Suspense fallback={<main id="main" className="page" aria-busy="true" />}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/ask/:chatId?" element={<Chat />} />
            <Route path="/library" element={<Library />} />
            <Route path="/library/:act" element={<Act />} />
            <Route path="/library/:act/:number" element={<Section />} />
            <Route path="/changes" element={<Changes />} />
            <Route path="/about" element={<About />} />
            <Route path="/contact" element={<Contact />} />
            <Route path="/login" element={<Login />} />
            <Route path="/signup" element={<Signup />} />
            <Route path="/reset-password" element={<ResetPassword />} />
            {/* Addresses from the first version of the site. */}
            <Route path="/services" element={<Navigate to="/#problems" replace />} />
            <Route path="/service-chat/:name?" element={<OldChat />} />
            <Route path="/resources" element={<Navigate to="/library" replace />} />
            <Route
              path="*"
              element={
                <Message title="There is no page here">
                  <p>
                    <a href="/">Go to the home page</a> or <a href="/library">look through the library</a>.
                  </p>
                </Message>
              }
            />
          </Routes>
        </Suspense>
      </ErrorBoundary>
      {!isChat && <Footer />}
    </div>
  );
};

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Pages />
      </BrowserRouter>
    </AuthProvider>
  );
}
