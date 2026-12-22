---
title: "Install famstack on your Mac"
description: "Install famstack on a Mac with Apple Silicon, step by step: prepare the Mac, run the installer, set up the family in the browser and get the family chat on your phone."
---

# Install famstack on your Mac

This page takes you from a Mac with Apple Silicon to a running family server.
At the end, your family chat is on your phone.
famstack also files your first letter.

The install takes about an hour.
The AI download takes 20 to 30 minutes of that time, and it runs in the background.

The [Admin Guide](../admin-guide.md) has the details for each step.
This page shows only the usual way.

> ⚠️ **Install famstack only on a Mac in your home network.** famstack uses plain HTTP and trusts your home network.
> Never install it on a server that the internet can reach.
> For access from outside the house, use a VPN, for example [Tailscale](https://famstack.dev/guides/tailscale-family-vpn-mac-home-server/).

## What do you need?

| You need | Why |
|---|---|
| A Mac with Apple Silicon (M1 or later) | famstack runs only on Apple Silicon. See [Which Mac?](https://famstack.dev/guides/prepare-your-mac-as-a-home-server/#which-mac). |
| 16 GB of memory, 32 GB for the best AI answers | The local AI uses most of the memory. See [Hardware](../admin-guide.md#hardware). |
| Free disk for the AI and your photos | The Docker images need 5 to 8 GB and the AI models up to 25 GB. See [A note on disk](../admin-guide.md#a-note-on-disk). |
| The Mac on power, in your home network | The family's phones connect to the Mac in the home network. |
| A phone with Element X | Element X is the free chat app for iPhone and Android. |

Keep the Mac awake, because a sleeping Mac runs nothing.
See [Keep the Mac awake](../admin-guide.md#keep-the-mac-awake) and the [energy settings](https://famstack.dev/guides/prepare-your-mac-as-a-home-server/#energy-and-sleep).

Give the Mac a fixed address in your router, because the phones use this address.
See [Before you start](../admin-guide.md#before-you-start-stable-iplan-address) and [Static IP](https://famstack.dev/guides/prepare-your-mac-as-a-home-server/#static-ip).

The guide [Set up your Mac as a home server](https://famstack.dev/guides/prepare-your-mac-as-a-home-server/) explains the other server settings: Ethernet, restarts after a power failure and backups.

## How do I prepare the Mac?

famstack needs two tools before the installer can start: Homebrew and Python 3.11 or newer.
**Homebrew** installs programs on a Mac.
It also installs Apple's Command Line Tools, which contain `git`.

1. Open the Terminal app.
2. To install Homebrew, run:

   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```

3. Run the commands that Homebrew shows under **Next steps**.
   They add `brew` to your terminal.
4. To install Python, run:

   ```bash
   brew install python
   ```

5. Open a new terminal tab (⌘T), because the new tab finds the new Python.

The Command Line Tools also contain a Python, version 3.9.
famstack does not use it, because it is too old.

You do not install Docker, OrbStack or oMLX yourself.
The installer does that.

## How do I get famstack?

To copy famstack to your Mac, run:

```bash
git clone https://github.com/famstack-dev/famstack.git
cd famstack
```

Do not put the folder in iCloud Drive or Dropbox, because their sync conflicts with Docker.

## How do I start the installer?

To start the installer, run:

```bash
./stack
```

The installer shows its name and a warning:

```
  famstack
  Your family's private server

  Everything stays on your network. Nothing leaves this machine.

  ⚠  Local network only. famstack runs plain HTTP and trusts your LAN.
     Never install it on a machine reachable from the public internet:
     no VPS, no forwarded ports. For remote access, use a VPN (e.g. Tailscale).
```

## Which version do I pick?

A fresh copy is on `main`, the work in progress.
The installer offers the newest tested releases first:

```
  Which version do you want to install?
    1) v0.5.0, the newest final release (recommended) (default)
    2) main, the work in progress
  › Number [1]
```

Press Enter to install the recommended release.
The version numbers on your Mac can be different.

Later, `./stack update` moves famstack from release to release.
See [Updating](../admin-guide.md#updating).

## What does the installer check?

The installer says what it does next and asks before it changes anything:

```
  What happens now
     1. Check the prerequisites: Homebrew and OrbStack.
     2. Prepare famstack. This can take a few minutes.
     3. Your browser opens. There you turn this Mac into your private family server.

  ? Start the installation? [Y/n]
```

Press Enter to start.
If you type `n`, the installer stops and changes nothing.

The installer then checks Homebrew and Docker:

```
  ✓  Homebrew installed
  ✓  Docker is running
  ✓  Writing stack.toml and the admin password
```

famstack runs its services in Docker containers.
**OrbStack** runs Docker on the Mac.

- **OrbStack is not installed:** the installer asks "Install OrbStack via Homebrew?".
  Answer `y`.
  OrbStack opens.
  Finish its setup and allow the Docker integration.
  Then open a new terminal tab (⌘T) and run `./stack` again.
- **OrbStack is not running:** start OrbStack from the Applications folder.
  The installer waits and asks "Check again?".

The installer writes `stack.toml`, the settings of this Mac.
It also writes `.stack/secrets.toml` with the passwords.
Keep a copy of this file like a password export.

## How should the AI run?

famstack uses a local AI to read letters, understand voice messages and answer questions.
The installer asks where this AI runs:

```
  How should famstack's AI run?
    1) famstack installs oMLX (recommended) (default)
    2) Your own AI server (address and key)
    3) No AI for now
  › Number [1]
```

| Choice | What happens |
|---|---|
| **1) famstack installs oMLX** | famstack installs oMLX on this Mac and downloads its models in the background. This takes 20 to 30 minutes. |
| **2) Your own AI server** | famstack uses a server that speaks the OpenAI API, on this Mac or on another computer. |
| **3) No AI for now** | Documents and photos work. Tags, the wiki and the diary wait for the AI. |

Press Enter for oMLX.
You can change the choice later on the setup page.
See [AI](../admin-guide.md#ai-ai).
To learn what a local AI does on a Mac, read [How local LLMs work on your Mac](https://famstack.dev/guides/how-local-llms-work-on-mac/).

## What does the terminal show at the end?

The installer starts **core**, famstack's base service.
Then it opens your browser and shows this screen:

```
famstack
Core is running. The rest happens in your browser.
The AI is set up in the background (20 to 30 minutes). The browser shows how far it is.

Your dashboard, on this Mac
   http://127.0.0.1:42002/dashboard?key=…
   From another computer: http://192.168.1.20:42000/dashboard

   It asks your name, then who else is at home.

  famstack status   See what's running
  famstack family   See the family once it is set up
```

If the browser does not open, copy the first address into the browser on this Mac.
The address contains the [admin key](../admin-guide.md#what-is-the-admin-key).
Only a browser on this Mac with this key can set up famstack.

The installer also adds the `famstack` command.
It works in any folder, for example `famstack status`.
If an older `famstack` command is already on your Mac, the installer leaves it alone.
The final screen then shows `./stack status`, and you run `./stack` in the famstack folder.

## How do I set up the family?

The browser asks for your name first.
You look after the server for the family.

![The first page: "hello." and a field for your first name](images/01-hello.png)

Type your first name and click **Let's begin**.

The next page asks who else is at home:

![The page "Who else is at home?" with the family name, the people and the web address](images/02-who-else.png)

1. Type your family's name, for example `Simpson`.
2. Type each person's first name and press Enter.
   The first two people are parents.
   Tap a name to change this, or to choose words like sister or brother.
3. Leave **Your family's own web address** empty, unless your family owns a web address.
   You cannot change it later.
4. Click **Continue**.

Each person gets an account in the chat, in Photos and in the memory.
The username is the first name in lowercase.

The page **Welcome home** follows.
Click **Start your journey** to go to the setup steps.

## What are the setup steps?

The setup page lists seven steps on the left.
Each step starts one part of famstack:

| Step | What it does |
|---|---|
| Your family | Shows the people. Done after the last page. |
| Family chat | Starts the chat server on this Mac. |
| Chat on your phone | Connects your phone to the family chat. |
| Your AI | Shows the AI's install, or lets you choose its route. |
| Photos and documents | Starts Photos, Documents and the memory. |
| Try it | Files your first letter. |
| Ready | Opens your dashboard. |

### Start the family chat

![The step "Start your family chat" with the button "Start the chat"](images/03-chat.png)

Click **Start the chat**.
famstack starts its chat server, Matrix, on this Mac.
The step then says **Your family chat runs**.

### Get the chat on your phone

![The step "Get the family chat on your phone" with a QR code and the sign-in steps](images/04-phone.png)

1. Scan the QR code with your phone's camera, not with the chat app.
   The code works once, for 10 minutes.
2. Open the link on the phone.
   The phone shows the same sign-in steps as the page.
3. Install **Element X** from the App Store or Google Play.
4. In Element X, tap **Sign in manually**, not "Sign in with QR code".
5. Change the server from `matrix.org` to the server address on the page.
   Type it in full, with `http://` at the front.
6. The app warns that the connection is not encrypted.
   Continue, because the connection stays in your home network.
7. Sign in with your username and your password.
   The page shows both.
   Write the password down, because it is also your password for Photos and Documents.
8. Allow notifications.
9. Turn on threads: **Settings › Labs › Threads**.
   Then close the app and open it again, because famstack answers in threads.

The page checks two things: **Your phone reaches famstack** and **Signed in to the chat**.

If the phone does not reach famstack, the page names the usual causes:

- The phone is in a guest Wi-Fi.
- A VPN is on in the phone.
- The iPhone blocks **Local Network** for Element X.
- The firewall of this Mac blocks the phone.

To use the chat on this Mac instead, open **Your phone can't reach famstack?** at the bottom.
To go on without the phone, click **Skip for now**.

### Choose how the AI runs

![The step "How should your AI run?" with three choices](images/05-ai.png)

If you chose oMLX in the terminal, this step shows the install and the download in percent.
You can go on to the next step meanwhile.
macOS asks for permissions during the install.

If you chose **No AI for now**, the step shows **Set up the AI now**.
It opens the three choices again.

### Start photos and documents

![The step "Start photos and documents" with three services](images/06-services.png)

Click **Start all three**.

| Service | What it does |
|---|---|
| Photos | Backs up every photo from every phone to this Mac. |
| Documents | Reads and files the letters that you photograph. |
| Memory | Writes the family wiki and the diary from what you send. |

Each service takes a few minutes for its first start.

### Try it: send your first letter

1. Photograph a letter with your phone.
2. Send the photo to the family chat.

famstack reads the letter, files it and answers in the chat.
The page shows **Filed:** and the title of the letter.
Without an AI, famstack files the letter without tags.

### Ready

![The step "Ready" with the button "Go to your dashboard"](images/07-ready.png)

Click **Go to your dashboard**.
The dashboard shows what runs and what happened.

## How do I open famstack later?

To open famstack, type its address into a browser:

| Where | Address |
|---|---|
| On the Mac that runs famstack | `localhost:42000` |
| On a phone or another computer at home | The Mac's address with port 42000, for example `192.168.1.20:42000` |
| In domain mode | Your family's own web address, for example `family.home.example.com` |

The address opens the dashboard.
To see the address for the other devices, run `famstack status`.
It shows the address as **Home address**.
On the Mac, `localhost:42000` goes on to the Mac's own page, `127.0.0.1:42002/dashboard`.
That page asks for the [admin key](../admin-guide.md#what-is-the-admin-key) once in each browser.
To get a link with the key, run `famstack devices admin-link`.

A phone or another computer must be paired first, because the dashboard shows the family's things.
See [How do the others get on?](#how-do-the-others-get-on).

The gear at the top right of the dashboard on the Mac opens the setup page.
A dot on the gear shows that a step is open or that more services can be added.

## How do the others get on?

Each person connects their own phone:

1. On this Mac, open the setup page in the browser.
   To get its address, run `famstack devices admin-link --page setup`.
2. Open the step **Your family**.
3. Click **Add a phone** next to the person.
4. The person scans the QR code and follows the steps on their phone.

To show the QR code in the terminal instead, run `famstack devices pair <username>`, for example `famstack devices pair marge`.

The phone shows the person's own username and password.
See [Connect your phones](../admin-guide.md#5-connect-your-phones) for Photos and for the chat on other computers.

## What if something goes wrong?

| Symptom | Cause | Fix |
|---|---|---|
| `./stack` says "stack requires Python 3.11 or newer". | The Mac has only the Python of the Command Line Tools. | Run `brew install python`, open a new terminal tab and run `./stack` again. |
| The installer says "Homebrew is not installed". | Homebrew is missing. | Install Homebrew with the command that the installer shows. Open a new terminal tab and run `./stack` again. |
| The installer says "Docker is not running". | OrbStack is not started. | Start OrbStack from the Applications folder. Answer `y` to "Check again?". |
| A service does not start and the log says that a port is in use. | Another program uses a port of famstack. | Find it with `lsof -nP -iTCP:<port> -sTCP:LISTEN` and stop it. See [Free ports](../admin-guide.md#free-ports). |
| The phone step stays at "Not reached yet". | A guest Wi-Fi, a VPN, the iPhone's Local Network permission or the Mac's firewall. | Run `famstack core firewall`. It names the fix for the firewall. |
| Element X warns that the server is not encrypted. | famstack uses plain HTTP in the home network. | Continue. For HTTPS, see [How to turn on HTTPS](../core-reference.md#how-to-turn-on-https). |
| The browser did not open. | The installer could not open it. | Copy the address of the final screen into a browser on this Mac. To get a new one, run `famstack devices admin-link`. |
| The AI step shows the download for a long time. | The models are large. | Wait. The other steps work meanwhile. |

If `./stack` stops in the middle, fix the cause and run `./stack` again.
The installer continues where it stopped.

For more cases, see [Troubleshooting](../admin-guide.md#troubleshooting).
For help, ask in [Discord](https://discord.gg/hfutdmmfBe) or open an issue on [GitHub](https://github.com/famstack-dev/famstack/issues).

## What can I try first?

Get a cup of coffee and your phone, and try these seven things.
Each one takes about 5 minutes.
Start with the family diary, because it is the main reason that famstack exists.
[Try famstack](https://famstack.dev/try/) shows the same steps with a short video for each.

### How do I start the family diary?

WhatsApp Status and Instagram Stories disappear after 24 hours.
Many of these moments are worth more in ten years than today.
Think of a first swim or a funny sentence at dinner.
Post them in the **Memories** room instead.
They stay on your Mac at home, not with a big tech company.

1. In Element X, open the **Memories** room.
2. Send a photo of your child or your partner.
3. Write one line about the moment right after the photo.
   For example, write "First swim without arm bands!".
   Do not send the line as a reply.
4. Record a voice message about the same moment.
   Everything that you send within 5 minutes becomes one memory.
   On a Mac with less than 24 GB, speech is off after the install.
   The voice message then waits until the admin turns speech on ([What does a 16 GB Mac get?](../admin-guide.md#what-does-a-16-gb-mac-get)).
5. Send `--` as a message of its own.
   It ends the memory.
   Within a few minutes, the archivist posts the diary card in the thread under your memory.
6. To see the diary, open the dashboard, tap **Family memory** and select **Diary** in the menu.

A memory without `--` gets its diary card the next morning at 7:30.

See [Memories](../use/memories.md).

### How do I file a recipe and an invoice?

You read a letter once and need it again months later, often in a hurry.
famstack files it now, and finds it again when you ask.

1. Take a photo of a recipe from a cookbook.
   Send it to the **Documents Room**.
   The photo shows 👀 while the archivist reads it and ✅ when it is filed.
2. Take a photo of an invoice, for example a bill from the dentist.
   Send it to the **Documents Room** too.
   The archivist answers in the thread under the photo.
   Its answer shows a short summary, the amounts and any to-do with its due day.
3. Ask about it.
   For example, type "When is the dentist bill due?".
   The archivist answers and links the invoice as its source.
4. On the dashboard, tap **Documents** and sign in with your user name and password.
   Paperless-ngx shows both documents, their text and their tags.
   Only admins have an account in Paperless-ngx.

See [Documents](../use/documents.md) and [Ask months later](../use/documents.md#ask-months-later).

### How do I keep my own notes?

A room with only you and the archivist keeps your links, ideas and voice memos.

1. In Element X, create a room called `My notes` and invite **Archivist**.
2. Send a link to an article that you want to read later.
   Write a few words with the link, for example "gift idea: https://...".
   The archivist keeps it as a bookmark with a summary.
3. Record a voice message with an idea or a to-do.
   The archivist writes down your words on your Mac and files them as a note.
   This step needs speech, which is off after the install on a Mac with less than 24 GB.
4. On the dashboard, tap **Family memory**.
   Your memory page shows your bookmarks and notes.

See [Your own notes](../use/notes.md#your-own-notes-a-capture-room) and [What is on my memory page?](../use/ask.md#what-is-on-my-memory-page).

### How do I plan something together in a topic room?

A topic room keeps the plan, the links and the photos of one topic in one place.
Christmas dinner is a good first topic.

1. In Element X, create a room called `Topic: Christmas dinner`.
   Invite **Archivist** and the people who plan with you.
2. Send `!config entries grouped` in the room.
   Then several messages in a row become one note.
   Without it, a short text stays a chat message.
3. Send the menu, a recipe link and who brings what.
   Send `--` as a message of its own when you are done.
   The archivist files your messages as a note and answers with its card.
4. Later, ask a question in the room.
   Start it with the archivist's name, for example "Archivist, who brings the dessert?".
   The archivist answers from the notes of the topic.
5. Tap the topic's tag on the card to open the **topic page**.
   It shows every note, link and list of the topic.

See [How to use a topic room](../use/notes.md#how-to-use-a-topic-room).

### What does Stacky do?

**Stacky**, the family agent, keeps [lists](../use/lists.md) and sets [reminders](../use/reminders.md).
Stacky is a beta.
To start Stacky, run `famstack up agent`.
Then write "Stacky, we need milk and eggs" in a room that Stacky is in.

Stacky needs a Mac with 24 GB or more.
It does not work with the smaller model of a Mac with 16 GB ([What does a 16 GB Mac get?](../admin-guide.md#what-does-a-16-gb-mac-get)).

### How do I back up the photos of my phone?

1. Install the Immich app and sign in with your famstack password.
2. Turn on **Background backup**.

From then on, every new photo goes to your Mac.
See [Photos](../use/photos.md#how-to-use-it).

### How do I bring in the family?

Add a phone for each person.
See [How do the others get on?](#how-do-the-others-get-on).
Then send the [User Guide](../user-guide.md) to your family.

## What next?

- Read [Documents](../use/documents.md) to see how famstack files a letter.
- Read the [Admin Guide](../admin-guide.md) for backups, updates and each service.
- Before you turn off the Mac, stop famstack. [Lifecycle](../admin-guide.md#lifecycle) tells how to stop and start it.
- Plan your backups with the [backup strategy for a Mac home server](https://famstack.dev/guides/backup-strategy-mac-home-server/).
- Move your old photos into Photos with [How to migrate your photo library to Immich](https://famstack.dev/guides/migrate-photo-library-to-immich/).
- Share photos in the family with [Immich for families](https://famstack.dev/guides/immich-family-sharing-setup/).
- Reach famstack from outside the house with [Tailscale](https://famstack.dev/guides/tailscale-family-vpn-mac-home-server/).
