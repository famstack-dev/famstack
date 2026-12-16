---
title: "Photos: automatic backup from every phone to your Mac"
description: "Back up photos and videos from every phone to your Mac at home with Immich. Private accounts, shared albums, face recognition and search, with no cloud."
---

# Photos: automatic backup from every phone to your Mac

Let's say your phone's storage is getting full. Or you want every family photo backed up automatically without a cloud subscription or a cable. That is what **Photos** is for. famstack runs **Immich** on your Mac at home. Each person gets their own account and photo library, and the Immich app backs up new photos from every phone in the background.

> Needs the `photos` stacklet. The admin turns it on during setup or with `./stack up photos` (see the [Admin Guide](../admin-guide.md#photos-photos)).

## How to use it

1. On your paired phone, open the famstack dashboard and tap **Photos**. The card shows the server address, your email and links to the Immich app. Tap **Your sign-in** to see your password.
2. Install the **Immich** app from the App Store or Google Play.
3. Open Immich and enter your server address: `http://<mac-ip>:42010`, or `photos.<your-domain>` if the admin set up a domain.
4. Sign in with your email and your famstack password. If the admin installed single sign-on, you can tap **Sign in with family account** instead.
5. Turn on **Background backup** in the app. From then on, your phone backs up new photos and videos to your Mac by itself.

Your phone uploads on the home Wi-Fi. For backup away from home, connect through your family's VPN, such as Tailscale.

## What you can do in Photos

| Feature | How it works |
|---|---|
| **Browse in the browser** | Open `http://<mac-ip>:42010` (or `photos.<your-domain>`) on any computer, or tap **Photos** on the dashboard. |
| **Private libraries and sharing** | Each person has their own account and library. Share selected photos with shared albums or partner sharing in Immich. |
| **Search, faces and maps** | Immich runs face recognition and smart search on your Mac. It also shows maps and photo memories. |
| **Change your password** | Open Immich in the browser, then select your picture (top right) > **Account Settings** > **Password**. |
| **Deleting a photo** | Deleting a photo on your phone also deletes it in Immich. If the admin set up backups, the backup archive keeps the original. |
| **Import old photo folders** | The admin can import existing folders from a drive or NAS and archive forwarded WhatsApp images. See [Photos (`photos`)](../admin-guide.md#photos-photos). |

## What you need

A Mac with famstack and the `photos` stacklet, with enough disk space for your photo library and about 20 percent extra for thumbnails. Every person needs the free Immich app on their phone. All photos stay on your Mac, with no cloud account.

## Related

- [Your phone and devices](devices.md): find your email and password on your paired phone
- [Memories](memories.md): pair photos with voice stories in the family diary
- [Photos (`photos`)](../admin-guide.md#photos-photos): importing old libraries and managing albums
