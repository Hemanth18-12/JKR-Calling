"use client";

import { AuthTimeoutError, withAuthDeadline } from "@/lib/auth-deadline";

import { BrandMark } from "@/components/brand-mark";
import { ThemeToggle } from "@/components/theme-toggle";

import { SignupRequest } from "@jkr/contracts";
import { ApiClientError, authApi } from "@jkr/sdk";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, FieldError, Input, PasswordInput, Label } from "@jkr/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, CheckCircle2, Loader2, MailCheck, RefreshCw, ShieldCheck, Clock } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { useForm } from "react-hook-form";

import {
  signInWithGoogle,
  signInWithGoogleRedirect,
  checkRedirectResult,
  isFirebaseConfigured,
  getFirebaseAuth,
} from "@/lib/firebase";

export default function SignupPage() {
  const router = useRouter();
  const [step, setStep] = React.useState<"form" | "otp">("form");
  const [pendingEmail, setPendingEmail] = React.useState<string>("");
  const [otpCode, setOtpCode] = React.useState("");
  const [otpError, setOtpError] = React.useState<string | null>(null);
  const [otpVerifying, setOtpVerifying] = React.useState(false);
  const [resendCooldown, setResendCooldown] = React.useState(0);
  const [resending, setResending] = React.useState(false);

  const [formError, setFormError] = React.useState<string | null>(null);
  const [popupBlocked, setPopupBlocked] = React.useState(false);
  const {
    register,
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<SignupRequest>({ resolver: zodResolver(SignupRequest) });

  const getRedirectTarget = React.useCallback(() => {
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const redirect = params.get("redirect");
      if (redirect && redirect.startsWith("/") && !redirect.startsWith("//") && !redirect.includes("\\")) {
        const target = new URL(redirect, window.location.origin);
        if (target.origin === window.location.origin) {
          return `${target.pathname}${target.search}${target.hash}`;
        }
      }
    }
    return "/app/dashboard";
  }, []);

  // Cooldown countdown timer
  React.useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = setInterval(() => {
      setResendCooldown((prev) => Math.max(0, prev - 1));
    }, 1000);
    return () => clearInterval(timer);
  }, [resendCooldown]);

  const [googleLoading, setGoogleLoading] = React.useState(false);
  const [googleSuccess, setGoogleSuccess] = React.useState(false);
  const [timerSeconds, setTimerSeconds] = React.useState(0);
  const [stepLabel, setStepLabel] = React.useState("Opening Google…");
  const [isOverTime, setIsOverTime] = React.useState(false);
  const redirectHandled = React.useRef(false);
  const timerIntervalRef = React.useRef<ReturnType<typeof setInterval> | null>(null);

  React.useEffect(() => {
    if (googleLoading) {
      setTimerSeconds(0);
      setIsOverTime(false);
      timerIntervalRef.current = setInterval(() => {
        setTimerSeconds((prev) => {
          const next = prev + 1;
          if (next >= 10) {
            setIsOverTime(true);
          }
          return next;
        });
      }, 1000);
    } else {
      if (timerIntervalRef.current) {
        clearInterval(timerIntervalRef.current);
        timerIntervalRef.current = null;
      }
    }
    return () => {
      if (timerIntervalRef.current) {
        clearInterval(timerIntervalRef.current);
      }
    };
  }, [googleLoading]);

  React.useEffect(() => {
    if (typeof window !== "undefined") {
      try {
        getFirebaseAuth();
      } catch {}
      fetch("/api/v1/health", { keepalive: true }).catch(() => {});

      const params = new URLSearchParams(window.location.search);
      const emailParam = params.get("email");
      if (emailParam) {
        setValue("email", emailParam);
      }

      // Check Firebase redirect result if returning from mobile redirect
      if (isFirebaseConfigured() && !redirectHandled.current) {
        redirectHandled.current = true;
        checkRedirectResult()
          .then(async (res) => {
            if (res?.idToken) {
              setGoogleLoading(true);
              setStepLabel("Verifying your account…");
              const user = await withAuthDeadline(signal => authApi.googleAuth({ id_token: res.idToken }, { signal }));
              if (!user) throw new Error("The server did not return a login session. Please try again.");
              if (user) {
                setStepLabel("Setting up your workspace…");
                setGoogleSuccess(true);
                setTimeout(() => {
                  window.location.href = getRedirectTarget();
                }, 300);
              }
            }
          })
          .catch((error) => {
            setGoogleLoading(false);
            setGoogleSuccess(false);
            setFormError(error?.message || "Google redirect authentication failed.");
          });
      }
    }
  }, [setValue, getRedirectTarget]);

  const handleGoogleSignUp = async () => {
    if (googleLoading) return;
    setGoogleLoading(true);
    setGoogleSuccess(false);
    setIsOverTime(false);
    setFormError(null);
    setPopupBlocked(false);
    setStepLabel("Opening Google…");

    try {
      const { idToken } = await withAuthDeadline(signInWithGoogle, 120_000);
      if (!idToken) {
        setGoogleLoading(false);
        return;
      }

      setStepLabel("Verifying your account…");

      const user = await withAuthDeadline(signal => authApi.googleAuth({ id_token: idToken }, { signal }));
      if (!user) throw new Error("The server did not return a login session. Please try again.");

      if (user) {
        setStepLabel("Setting up your workspace…");
        setGoogleSuccess(true);
        setTimeout(() => {
          window.location.href = getRedirectTarget();
        }, 300);
      }
    } catch (err: any) {
      setGoogleSuccess(false);
      setGoogleLoading(false);
      if (err instanceof AuthTimeoutError) {
        setFormError(err.message);
      } else if (err?.code === "auth/popup-closed-by-user") {
        setFormError(null);
      } else if (err?.code === "auth/cancelled-popup-request") {
        // Ignored
      } else if (err?.code === "auth/unauthorized-domain") {
        const host = typeof window !== "undefined" ? window.location.hostname : "this domain";
        setFormError(
          `Domain "${host}" is not authorized in Firebase. Add "${host}" to Firebase Console > Authentication > Settings > Authorized Domains.`
        );
      } else if (err?.code === "auth/popup-blocked") {
        setPopupBlocked(true);
        setFormError("The Google sign-up pop-up was blocked by your browser. Click 'Open Google Sign-Up with Redirect' below to proceed.");
      } else if (err?.code === "auth/network-request-failed") {
        setFormError("Network error connecting to Google. Please check your connection.");
      } else {
        const rawMsg = err instanceof ApiClientError ? err.message : (err?.message || "");
        if (rawMsg.includes("QueuePool") || rawMsg.includes("timeout") || rawMsg.includes("timed out") || rawMsg.includes("database")) {
          setFormError("Server is experiencing high traffic. Please try again or sign up with email below.");
        } else {
          setFormError(rawMsg || "Google authentication could not be completed. Please try again.");
        }
      }
    }
  };

  const handleGoogleRedirectSignUp = async () => {
    if (googleLoading) return;
    try {
      setGoogleLoading(true);
      setStepLabel("Redirecting to Google…");
      await withAuthDeadline(signInWithGoogleRedirect);
    } catch (err: any) {
      setGoogleLoading(false);
      setFormError(err?.message || "Could not redirect to Google. Please check your browser settings.");
    }
  };

  const onSubmit = async (data: SignupRequest) => {
    setFormError(null);
    try {
      const res = await withAuthDeadline(signal => authApi.signup(data, { signal }));
      if ("status" in res && res.status === "otp_required") {
        setPendingEmail(data.email);
        setStep("otp");
        setResendCooldown(60);
        setOtpCode("");
        setOtpError(null);
      } else {
        window.location.href = getRedirectTarget();
      }
    } catch (err) {
      setFormError(err instanceof ApiClientError || err instanceof AuthTimeoutError ? err.message : "Something went wrong. Please try again.");
    }
  };

  const handleVerifyOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!otpCode || otpCode.trim().length !== 6) {
      setOtpError("Please enter the 6-digit code.");
      return;
    }
    setOtpError(null);
    setOtpVerifying(true);
    try {
      const user = await withAuthDeadline(signal => authApi.verifyOtp({
        email: pendingEmail,
        purpose: "signup",
        code: otpCode.trim(),
      }, { signal }));
      if (user?.is_platform_super_admin) {
        window.location.href = "/admin";
      } else {
        window.location.href = getRedirectTarget();
      }
    } catch (err) {
      setOtpError(err instanceof ApiClientError || err instanceof AuthTimeoutError ? err.message : "Verification failed. Please check the code and try again.");
    } finally {
      setOtpVerifying(false);
    }
  };

  const handleResend = async () => {
    if (resendCooldown > 0 || resending) return;
    setResending(true);
    setOtpError(null);
    try {
      await withAuthDeadline(signal => authApi.resendOtp({ email: pendingEmail, purpose: "signup" }, { signal }));
      setResendCooldown(60);
    } catch (err) {
      setOtpError(err instanceof ApiClientError || err instanceof AuthTimeoutError ? err.message : "Could not resend code. Please try again.");
    } finally {
      setResending(false);
    }
  };

  // 3D Card tilt physics
  const cardRef = React.useRef<HTMLDivElement>(null);
  const [tilt, setTilt] = React.useState({ x: 0, y: 0, glareX: 50, glareY: 50, active: false });

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!cardRef.current) return;
    const rect = cardRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const centerX = rect.width / 2;
    const centerY = rect.height / 2;
    const rotateX = ((y - centerY) / centerY) * -6;
    const rotateY = ((x - centerX) / centerX) * 6;
    const glareX = (x / rect.width) * 100;
    const glareY = (y / rect.height) * 100;
    setTilt({ x: rotateX, y: rotateY, glareX, glareY, active: true });
  };

  const handleMouseLeave = () => {
    setTilt({ x: 0, y: 0, glareX: 50, glareY: 50, active: false });
  };

  return (
    <div className="auth-page relative flex min-h-[100dvh] items-center justify-center px-4 py-16">
      {/* Subtle background grid pattern */}
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(#ffffff08_1px,transparent_1px)] [background-size:24px_24px]" aria-hidden="true" />

      <ThemeToggle className="absolute right-4 top-4 !h-11 !w-11" />
      <div className="relative w-full max-w-[416px]">
        {/* Logo */}
        <div className="mb-6 flex flex-col items-center gap-2.5">
          <Link href="/" aria-label="JKR Calling home"><BrandMark /></Link>
          <div className="text-center">
            <h1 className="font-display text-[2rem] font-semibold tracking-tight text-foreground">JKR Calling</h1>
            <p className="text-xs text-muted-foreground mt-0.5">Create your workspace: it&apos;s free</p>
          </div>
        </div>

        {/* Clean Surface Card */}
        <Card className="relative border-border/80 bg-surface shadow-sm overflow-hidden">
          {/* Specular glare reflection moving in 3D */}
          <div
            className="pointer-events-none absolute inset-0 z-20 transition-opacity duration-200"
            style={{
              opacity: tilt.active ? 0.35 : 0,
              background: `radial-gradient(circle at ${tilt.glareX}% ${tilt.glareY}%, rgba(255, 212, 0, 0.25) 0%, transparent 60%)`,
            }}
            aria-hidden="true"
          />

          {/* Smooth full-card overlay on successful signup/login navigation */}
          {googleSuccess && (
            <div className="absolute inset-0 z-30 flex flex-col items-center justify-center bg-background/95 backdrop-blur-sm p-6 text-center animate-in fade-in duration-200">
              <Loader2 className="h-7 w-7 animate-spin text-primary mb-3" />
              <p className="font-semibold text-foreground text-sm">Account Verified</p>
              <p className="text-xs text-muted-foreground mt-1">Opening your workspace...</p>
            </div>
          )}

          {step === "form" ? (
            <>
              <CardHeader className="pb-4 relative z-10">
                <CardTitle className="font-display text-xl font-semibold">Create your account</CardTitle>
                <CardDescription className="flex items-center gap-1.5 text-xs">
                  <ShieldCheck className="h-3.5 w-3.5 text-secondary" />
                  We will send a 6-digit verification code to your email.
                </CardDescription>
              </CardHeader>
              <CardContent className="relative z-10">
                {/* 10-Second Progress Card when signing up */}
                {googleLoading && (
                  <div className="mb-4 rounded-xl border border-primary/30 bg-primary/5 p-4 shadow-sm animate-in fade-in duration-200">
                    <div className="flex items-center justify-between mb-2">
                      <div className="flex items-center gap-2">
                        <Loader2 className="h-4 w-4 animate-spin text-primary" />
                        <span className="text-xs font-semibold text-foreground">Setting up your account…</span>
                      </div>
                      <span className="text-xs font-mono font-bold text-primary bg-primary/10 px-2 py-0.5 rounded-full">
                        {timerSeconds}s elapsed
                      </span>
                    </div>

                    {/* Live Progress Bar */}
                    <div className="w-full bg-border/60 h-2 rounded-full overflow-hidden mb-2.5">
                      <div
                        className="bg-primary h-full transition-all duration-500 ease-out rounded-full"
                        style={{
                          width: `${Math.min(96, Math.max(15, timerSeconds * 10))}%`,
                        }}
                      />
                    </div>

                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span className="font-medium text-foreground">{stepLabel}</span>
                      <span className="text-[11px]">Waiting for Google or server</span>
                    </div>

                    {timerSeconds >= 5 && !isOverTime && (
                      <p className="mt-2 text-[11px] text-amber-500/90 bg-amber-500/10 rounded-md p-1.5 flex items-center gap-1.5 animate-in fade-in">
                        <Clock className="h-3 w-3 shrink-0" />
                        Waking up our servers, first login can take a few seconds.
                      </p>
                    )}

                    {isOverTime && (
                      <div className="mt-3 pt-3 border-t border-border/80 text-xs animate-in fade-in">
                        <p className="text-muted-foreground mb-2">
                          Signing in is taking longer than usual.
                        </p>
                        <div className="flex items-center gap-2">
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => window.location.reload()}
                            className="h-8 text-xs font-medium"
                          >
                            <RefreshCw className="h-3 w-3 mr-1" />
                            Reload and try again
                          </Button>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {popupBlocked && (
                  <Button
                    type="button"
                    variant="default"
                    onClick={handleGoogleRedirectSignUp}
                    className="w-full h-10 mb-3 text-xs font-semibold bg-primary text-primary-foreground hover:bg-primary/90 flex items-center justify-center gap-2"
                  >
                    <ArrowLeft className="h-3.5 w-3.5 rotate-180" />
                    Open Google Sign-Up with Redirect
                  </Button>
                )}

                <Button
                  type="button"
                  variant="outline"
                  onClick={handleGoogleSignUp}
                  disabled={googleLoading || googleSuccess}
                  className="w-full flex items-center justify-center gap-2.5 h-10 border-border/80 bg-background/50 hover:bg-muted font-medium text-foreground transition-all shadow-sm mb-4"
                >
                  {googleSuccess ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-500 animate-in fade-in" />
                  ) : googleLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin text-primary" />
                  ) : (
                    <svg className="h-4 w-4" viewBox="0 0 24 24">
                      <path
                        fill="#4285F4"
                        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                      />
                      <path
                        fill="#34A853"
                        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                      />
                      <path
                        fill="#FBBC05"
                        d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                      />
                      <path
                        fill="#EA4335"
                        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                      />
                    </svg>
                  )}
                  <span className="text-xs sm:text-sm font-medium">
                    {googleLoading ? stepLabel : "Continue with Google"}
                  </span>
                </Button>

                <div className="relative my-4 flex items-center justify-center">
                  <div className="absolute inset-0 flex items-center">
                    <div className="w-full border-t border-border/60" />
                  </div>
                  <span className="relative bg-surface px-2 text-xs uppercase text-muted-foreground font-medium">
                    Or continue with email
                  </span>
                </div>

                <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
                  <div>
                    <Label htmlFor="full_name">Full name</Label>
                    <Input id="full_name" autoComplete="name" className="mt-1.5" {...register("full_name")} />
                    <FieldError>{errors.full_name?.message}</FieldError>
                  </div>
                  <div>
                    <Label htmlFor="email">Email</Label>
                    <Input id="email" type="email" autoComplete="email" className="mt-1.5" {...register("email")} />
                    <FieldError>{errors.email?.message}</FieldError>
                  </div>
                  <div>
                    <Label htmlFor="password">Password</Label>
                    <PasswordInput
                      id="password"
                      autoComplete="new-password"
                      className="mt-1.5"
                      {...register("password")}
                    />
                    <FieldError>{errors.password?.message}</FieldError>
                    <p className="mt-1.5 text-xs text-muted-foreground">At least 10 characters.</p>
                  </div>
                  {formError ? (
                    <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-danger animate-in fade-in">
                      {formError}
                    </div>
                  ) : null}
                  <Button type="submit" aria-label="Create account" className="w-full font-bold shadow-md" variant="gradient" loading={isSubmitting}>
                    Continue &amp; Send OTP
                  </Button>
                </form>
                <p className="mt-5 text-center text-sm text-muted-foreground">
                  Already have an account?{" "}
                  <Link href="/login" className="font-semibold text-primary hover:underline">
                    Log in
                  </Link>
                </p>
              </CardContent>
            </>
          ) : (
            /* Step 2: 6-Digit OTP Verification Screen */
            <>
              <CardHeader className="pb-4">
                <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10 text-primary border border-primary/20">
                  <MailCheck className="h-5 w-5" />
                </div>
                <CardTitle className="font-display text-xl font-semibold">Verify your email</CardTitle>
                <CardDescription className="text-xs leading-relaxed">
                  We sent a 6-digit code to <strong className="text-foreground">{pendingEmail}</strong>.
                </CardDescription>
              </CardHeader>
              <CardContent className="relative z-10">
                <form onSubmit={handleVerifyOtp} className="space-y-4">
                  <div>
                    <Label htmlFor="otp">Enter 6-digit code</Label>
                    <Input
                      id="otp"
                      type="text"
                      inputMode="numeric"
                      pattern="[0-9]*"
                      maxLength={6}
                      autoFocus
                      placeholder="• • • • • •"
                      className="mt-1.5 text-center text-2xl tracking-[0.5em] font-mono font-bold h-12"
                      value={otpCode}
                      onChange={(e) => {
                        const val = e.target.value.replace(/\D/g, "").slice(0, 6);
                        setOtpCode(val);
                      }}
                    />
                    <p className="mt-1.5 text-xs text-muted-foreground text-center">Code expires in 10 minutes.</p>
                  </div>

                  {otpError ? (
                    <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-danger animate-in fade-in">
                      {otpError}
                    </div>
                  ) : null}

                  <Button
                    type="submit"
                    className="w-full font-bold shadow-md"
                    variant="gradient"
                    loading={otpVerifying}
                    disabled={otpCode.length !== 6}
                  >
                    Verify &amp; Create Workspace
                  </Button>
                </form>

                <div className="mt-5 flex flex-col items-center gap-3 text-xs">
                  <button
                    type="button"
                    disabled={resendCooldown > 0 || resending}
                    onClick={handleResend}
                    className="flex items-center gap-1.5 text-primary hover:underline disabled:text-muted-foreground disabled:no-underline font-medium"
                  >
                    <RefreshCw className={`h-3 w-3 ${resending ? "animate-spin" : ""}`} />
                    {resendCooldown > 0 ? `Resend code in ${resendCooldown}s` : "Didn't receive code? Resend"}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setStep("form");
                      setOtpError(null);
                    }}
                    className="flex items-center gap-1 text-muted-foreground hover:text-foreground transition-colors"
                  >
                    <ArrowLeft className="h-3 w-3" /> Back to details
                  </button>
                </div>
              </CardContent>
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
