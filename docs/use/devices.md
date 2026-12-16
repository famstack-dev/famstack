---
title: "Your phone and devices: pair, chat and manage access"
description: "Pair your phone with famstack, sign in to the family chat on your phone or computer, add a laptop or tablet, find your password and remove a lost phone."
---

# Your phone and devices: pair, chat and manage access

To use famstack, do three steps once on your phone:

1. [Pair your phone](#how-do-i-pair-my-phone) with famstack.
2. [Get the family chat](#how-do-i-get-the-chat-on-my-phone) on your phone.
3. [Turn on threads](#why-turn-on-threads) in the chat app.

## What is a paired device?

A **paired device** is a phone, a laptop or a tablet that famstack knows. Pairing gives you these:

- These open as you: the dashboard, the memory pages, the family wiki and the links in the chat. famstack asks for no password there.
- Your phone shows your username and your password for the chat app and the other apps.
- You can remove a lost phone from your other devices.

Your phone's lock screen protects these pages.

## How do I pair my phone?

Ask the person who looks after famstack. They show a QR code on the Mac's screen. Point your phone's camera at the code and open the link. Your phone must be on the home Wi-Fi, because the code opens an address on the home network.

<table>
<tr>
<td align="center"><img src="../assets/pair-2-code.png" width="300" alt="The Mac shows Add Homer's phone with a QR code"></td>
<td align="center"><img src="../assets/pair-3-paired.png" width="200" alt="The phone shows This phone is now Homer's, with the app and the sign-in"></td>
</tr>
<tr>
<td align="center">On the Mac: the QR code</td>
<td align="center">On the phone: after the scan</td>
</tr>
</table>

The code works once, for 10 minutes. If it has expired, ask for a new one.

No QR code at hand? Open the family's home address on your phone and wait for an admin to allow it. The steps are the same as for [a laptop](#how-do-i-add-a-laptop-or-a-tablet).

> **For the admin.** On the Mac, click famstack in the menu bar, then **Setup…**. In **Your family**, click **Add a phone** next to the person. The [Admin Guide](../admin-guide.md#how-does-a-device-get-paired) has all ways to pair.

## How do I get the chat on my phone?

The family chat runs on your own Mac, not on matrix.org. You read it with **Element X**, a free app for iPhone and Android. Do not install the older app "Element".

After the scan, your phone shows your name and a button for Element X. It also shows your sign-in: the server, your username and your password. Write down the password. Later, your [profile](#where-are-my-devices-and-my-password) shows it again.

Tap **Next: sign in step by step**. The page shows each step with your own values and **Copy**.

<img src="../assets/sign-in-steps.png" width="220" alt="The sign-in guide on the phone, with eight steps">

Two steps go wrong most often:

- **Sign in manually.** Tap **Sign in manually**, not **Sign in with QR code**. You need no new account.
- **Type the server in full.** Change the server from `matrix.org` to your family's server. Type it with `http://` at the start, for example `http://192.168.1.20:42031`. Without `http://`, the app tries HTTPS and cannot connect.

The app then warns that the connection has no HTTPS. On your home network this is correct. Continue.

Allow notifications. Without them, your phone does not ring for a new message.

## Why turn on threads?

The archivist answers in threads. You correct a filing in its thread. Each diary card is in the thread under its memory. Without threads, all these replies are in one long list.

To turn on threads in Element X:

1. Tap **Settings > Labs > Threads**.
2. Close Element X and open it again.

## How do I get the chat on a computer?

1. Install Element for your computer from [element.io/download](https://element.io/download).
2. Open Element and click **Sign in**.
3. Next to the server, click **Edit**. Type the server address in full, with `http://`.
4. Sign in with your username and your password.
5. If Element asks you to confirm that it is you, accept the request in Element X on your phone.

## Your devices

### How do I add a laptop or a tablet?

Your paired phone allows the new device.

1. On the laptop, open the family's home address, for example `http://simpson.local:42000`. The person who looks after famstack knows it.
2. The laptop shows **This browser does not know you yet** and a code such as `K7MP-4XQD`.
3. Point your phone's camera at the QR code on the laptop. Or open famstack on your phone, tap **Add a device** and type the code.
4. Your phone asks **Add this browser as Homer's?** Tap **Allow**.

<img src="../assets/laptop-code.png" width="360" alt="The laptop shows This browser does not know you yet, a QR code and the code">

The laptop then opens the dashboard by itself. The code works for 10 minutes.

If you have no paired phone yet, keep the page open. Every admin gets a message in the chat with the code. Tell them the code that your screen shows. When an admin allows it, the browser opens the dashboard.

### Where are my devices and my password?

Your profile shows them. Tap **Your devices** in the top bar, or open **Your profile** on your memory page.

<img src="../assets/devices-profile.png" width="220" alt="The profile on the phone: email, password and the list of devices">

The profile shows these:

- Your email.
- Your password, with **Show** and **Copy**. The chat app and the photos app ask for it once.
- Your devices. Each device says when famstack last saw it. A device that famstack did not see for 30 days says since when.

Your password shows only on your own paired devices. A shared device, such as the screen in the living room, shows no password. On the dashboard, each app's card also has **Your sign-in**. It shows your username and your password.

On the dashboard, tap a name in the family row to see a short version of that person's profile. To close it, tap the name again or press Escape. On another person's profile, you see the name and a link to the memory page. Their devices and their password show only on their own phone.

### How do I remove a lost phone?

Remove the phone from another of your devices:

1. Open famstack on your laptop or on another paired device.
2. Tap **Your devices** in the top bar.
3. Tap **Remove** next to the lost phone.

The lost phone then opens no famstack page. A new password does not help, because the phone uses its own key. If you have no other paired device, ask the person who looks after famstack. They remove it on the Mac.

## Related

- [User Guide](../user-guide.md): overview of what famstack can do
- [Photos](photos.md): connect the Immich app on your phone
- [How famstack works](how-it-works.md): rooms, bots and cards
