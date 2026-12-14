# CourseVault for Android

Runs the CourseVault Flask server inside the app (via Chaquopy) and shows it in a WebView. Data stays on the phone. Install the APK, open it, sign up.

Build: push this folder to a GitHub repo. `.github/workflows/build.yml` builds the APK and attaches it to a Release; share that Release link.

- Package `com.tshepisokaise.coursevault`; port 5757, so it never clashes with the Termux version on 5000.
- The web app lives in `app/src/main/assets/coursevault/`. Rebuild after changing it.
- Google sign-in is hidden in this app (Google blocks it inside WebViews). Email and password works.
