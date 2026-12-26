# Setting up Google sign-in

Optional. Without it, the setup key (`bash scripts/demo.sh token`) signs in one owner on this computer. With it, you
and the people you list sign in with Google, each with their own checks.

You need a Google account and about ten minutes. **Only you can do this**: the client secret goes from Google's page
into your own terminal. Never paste it into a chat, an issue or a file that Git tracks.

Google renames these pages now and then. The names below were checked against Google's help pages on 24 Dec 2026; the
whole path has not yet been walked with a real client.

## 1. Tell Google about the app
1. Open <https://console.developers.google.com/auth/clients> and create a project, or pick one.
2. If Google asks you to set up the app first, give it a name (for example "CheckoutLens") and your email address.
   For the audience choose **External**. It can stay in **Testing**: CheckoutLens asks only for your name and email
   address, and for those Google does not require a list of test users.

## 2. Create the client
1. On **Clients**, choose **Create client**, then **Web application**.
2. Under **Authorized redirect URIs** add exactly this, with no slash at the end:

   ```
   http://127.0.0.1:8080/auth/google/callback
   ```

3. Create it and keep the page open. **Google shows the full client secret only once.**

## 3. Give the three values to CheckoutLens
In the project folder:
```bash
bash scripts/demo.sh google
```
It asks for the client ID, the client secret (not shown as you type) and your own Google address, which becomes the
admin. It saves them in `.env`, which Git ignores. Then restart:
```bash
bash scripts/demo.sh
```
Open <http://127.0.0.1:8080/> and choose "Continue with Google". The first admin to sign in takes over the checks made
with the setup key. From then on the setup key works only for scripts.

## Letting someone else in
Add their Google address to `CL_ALLOWED_EMAILS` in `.env`, separated by commas, and run `bash scripts/demo.sh` again.
Take an address off the list and restart to shut someone out. The admin page can also switch an account off at once.
The address above works only on this computer, so today this means other people using this computer.

## If it does not work
| What you see | What to do |
|---|---|
| Google says `redirect_uri_mismatch` | The address in step 2 must match exactly: `http`, `127.0.0.1` and not `localhost`, port `8080`, no slash at the end. Google can take from five minutes to a few hours to apply a change |
| "That Google account isn't on the list" | You signed in with an address that is not in `CL_ADMIN_EMAILS` or `CL_ALLOWED_EMAILS` |
| "Google didn't answer" | Check the internet connection. A wrong client secret shows this message too: run step 3 again |
| The stack does not start | `bash scripts/demo.sh check` shows the reason. A client ID without a secret or an admin address stops it on purpose |
| You lost the client secret | Add a new secret on the client's page at Google, run step 3 again, then remove the old one |

To go back to the setup key, delete the `CL_GOOGLE_CLIENT_ID` line from `.env` and restart.

## What Google and CheckoutLens learn
CheckoutLens receives your Google account number, name and email address, and stores those three. It never sees your
password. Google learns that you signed in to this app. Your bills and checks are never sent to Google.

## On a server
Not tried with a real Google client yet, and a public launch has not been approved. The deployment files are ready for it:
the API still has no route to the internet, except through a proxy that allows Google's token address
(`oauth2.googleapis.com`) and nothing else. `scripts/edge_smoke.sh` checks that in CI. For a server:
1. Add `https://<your address>/auth/google/callback` to the client's redirect URIs.
2. Set the client ID, secret and `CL_ADMIN_EMAILS` through the host's secret store.
