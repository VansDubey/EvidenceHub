import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useNavigate } from "react-router-dom";
import { useAuth } from "./AuthContext.jsx";

const loginSchema = z.object({
  username: z.enum(["user", "approver"]),
  password: z.string().min(1, "Enter your password."),
});

export function LoginPage() {
  const navigate = useNavigate();
  const { signIn } = useAuth();
  const [requestError, setRequestError] = useState("");
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm({ defaultValues: { username: "user", password: "" } });

  async function submit(values) {
    setRequestError("");
    const parsed = loginSchema.safeParse(values);
    if (!parsed.success) {
      const issue = parsed.error.issues[0];
      setError(issue.path[0] ?? "root", { message: issue.message });
      return;
    }

    try {
      await signIn(parsed.data);
      navigate("/", { replace: true });
    } catch {
      setRequestError("Sign in failed. Check the mock account and try again.");
    }
  }

  return (
    <main className="login-screen">
      <section className="card login-card" aria-labelledby="login-title">
        <a className="login-wordmark" href="/" aria-label="EvidenceHub">EvidenceHub</a>
        <h1 id="login-title">Sign in</h1>
        <form onSubmit={handleSubmit(submit)} noValidate>
          <label htmlFor="username">Username</label>
          <input id="username" autoComplete="username" {...register("username")} />
          {errors.username ? <p className="field-error">Choose user or approver.</p> : null}

          <label htmlFor="password">Password</label>
          <input id="password" type="password" autoComplete="current-password" {...register("password")} />
          {errors.password ? <p className="field-error">{errors.password.message}</p> : null}

          {requestError ? <p className="login-error" role="alert">{requestError}</p> : null}
          <button className="button button-primary login-submit" disabled={isSubmitting} type="submit">
            {isSubmitting ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <p className="login-hint">Mock accounts: user and approver</p>
      </section>
    </main>
  );
}
