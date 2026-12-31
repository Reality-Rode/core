# Approve proposals from your phone

The dashboard can open a small page on your home network where a phone you connect can read, approve and reject staged proposals from every organization. It is off until you turn it on.

## Connect a phone

1. Open **Data and settings** in the dashboard and choose **Turn on phone approvals**.
2. On your phone, on the same Wi-Fi, open the address shown there, such as `https://192.168.1.20:5175`. Type `https://` too.
3. Your phone warns that the connection isn't private, because your computer made the certificate itself. Continue only on your own Wi-Fi.
4. Choose **Connect a phone** in the dashboard and enter the 8-digit code on your phone. The code works once, for five minutes and five tries.

The phone stays signed in for 30 days. **Disconnect** in the dashboard ends that at once. **Sign out of this phone** does the same from the phone. The page is available while the dashboard runs, and comes back when the dashboard restarts. **Turn off phone approvals** closes it. If the dashboard says that a change could not be saved, keep it running until the message is gone. Connected phones can use it again when you turn it back on, unless you disconnect them.

If the page doesn't load:

- Check that the phone is on the same network. Guest Wi-Fi is often kept apart.
- The computer's firewall must allow Node to accept connections on that port. If you add a rule, limit it to TCP port 5175 and your local subnet.
- The page is open on one address only. The first time, the dashboard picks it. If the computer has several, or your router gave it a new one, choose the right one in **Data and settings**. You can also reserve the address in the router. A new address needs a new sign-in.
- If another program uses port 5175, set `RR_PHONE_PORT` to a free port and restart the dashboard.

## What the phone can do

The phone can only list staged proposals, open one, approve it and reject it. It has no access to the rest of the dashboard, its files or its other actions.

Opening a proposal shows the full diff, warnings and check results. Invisible characters are shown as codes, such as `[U+202E]`. Approving publishes exactly the version you read. If the proposal or the live definition has changed since, nothing is published and you read it again.

Some proposals need Studio on the computer. The phone shows why and does not offer to approve them:

- The change removes a safeguard.
- Part of its text looks like a password or key, so the dashboard hides it. You could not read all of what you approve.
- A run or session in progress still uses the definition, or that could not be checked.
- The review is out of date or incomplete.

Studio on the computer is also where you choose a team for a new workflow. For most proposals, the revision history names `studio-phone` as the author of a decision made on a phone. Approvals of chat rules and organization manager proposals don't record this.

## How it is protected

- **A server of its own.** The dashboard stays on this computer only. The phone page is a separate server with three fixed files and six requests. A dashboard that is itself open to the network never starts it.
- **Encrypted.** All traffic uses HTTPS, so others on the Wi-Fi can't read proposals or copy the sign-in. The certificate is self-made and lasts about 13 months. When it is replaced, your phone shows the warning again.
- **Home network only.** It listens on one IPv4 address of this computer, the one shown in **Data and settings**, and refuses callers without a private address. Requests must use the numeric address and come from the page itself.
- **Little is stored.** The certificate, its key and a hash of each phone's sign-in are in `.reality-rode/phone-access` in your user folder, one file for each checkout. They are not part of record backups. On Windows they are as private as your user folder.

Limits:

- The certificate can't prove to your phone that it reached your computer. Someone who controls the network during your first visit, or whose warning you accept later, could stand in between. If the warning comes back unexpectedly, don't continue. Check the address in **Data and settings** first.
- Anyone who can use your unlocked phone can approve proposals. Disconnect a phone that is lost.
- When the computer joins another network, the page closes and comes back with its address. If the other network happens to give the computer the same address, the page opens there too. Without a code, others there can only load the sign-in page.
