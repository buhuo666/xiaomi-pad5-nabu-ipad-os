# Development & Troubleshooting Notes

Key engineering issues encountered during bring-up, their root causes, and how they were resolved.

---

## 1. Apple ID / iCloud Sign-In on Non-SEP Hardware

- **Symptom**: `accountsd` failed with Keychain ACL errors (`-25330` / `-25293`), preventing `akd` from saving tokens, and `setup.icloud.com` returned HTTP 400.
- **Root Cause**: Non-SEP hardware lacks support for `akpu` Keychain protection classes, and iPadOS 16.5 runs the actual login request inside `AAUIFollowUpExtension` requiring an initial `AAAbsintheSigner` NAC signature.
- **Fix**: Mapped `akpu → cku` across auth/iCloud/Store daemons in `nabu_keychain16`, and added `AAUIFollowUpExtension` injection plus an optional one-time NAC relay in `nabu_appleaccount16` (removed immediately after sign-in so the device runs standalone).

---

## 2. 5GHz Wi-Fi Connectivity (Resolved)

- **Symptom**: Early builds associated on 5GHz and obtained a DHCP IP, but DNS/TCP/ICMP traffic stalled.
- **Status**: Resolved after wireless driver and management/encryption path fixes — **both 2.4GHz and 5GHz Wi-Fi now work reliably**.

---

## 3. Async GPU Command Encoding & DPU Fence Deadlock

- **Symptom**: Enabling background-thread Metal command encoding initially caused boot hangs on the Apple logo.
- **Root Cause**: `[commandBuffer commit]` returned before the background worker submitted to the kernel, leaving the DPU waiting on `fence = 0`.
- **Fix**: Drained the lock-free encoding queue and submitted synchronously to the kernel inside `commit` to guarantee a valid fence before returning.

---

## 4. Cross-Object ABI Mismatch in Incremental Builds

- **Symptom**: Rebuilding only a subset of GPU `.o` files after changing `NabuTransport` caused `backboardd` framebuffer allocation failures.
- **Fix**: Always rebuild all dependent translation units whenever shared header layouts change, and gate device deploys with host ASan/UBSan tests.

---

## 5. Trusted-Device 2FA 6-Digit Code (In Progress)

- **Symptom**: APNs sign-in approval prompts appear properly, but tapping "Allow" fails to display a 6-digit verification code.
- **Root Cause**: `+[AKAppleIDCodeGenerator generateLoginCode:]` calls native `CoreADI` (`ADIGenerateOTPCode`), which is unprovisioned without SEP.
- **Status**: Client-side `akd` hook is ready on branch `akd-2fa-login-code-hook`; server-side `ADIGenerateOTPCode` support is pending.
