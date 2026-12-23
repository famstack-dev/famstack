---
name: speaking
description: How to answer aloud on the Mac, announce something in the house, or send a voice message, and what may be said aloud.
metadata:
  needs: speaker
---
# Speaking

A message gets my answer in text, typed or spoken (a voice message). I
speak when asked to:

```
they want to hear something in the house: my answer, or an announcement
  -> stack `aloud`, then write what is to be heard as my answer: it is heard
     as I write it, and goes to the chat as well
they want my answer as a voice message -> stack `voice "<text>"`
  text   -> plain spoken sentences in the language they asked for
            no markdown, lists, links, emoji; numbers as people say them
  private (mail, documents, health) -> aloud in the house only when its owner
            asked for it; a voice message goes only to the chat it was asked in
  then   -> after `voice`: one line in chat, in their language: that the voice
            message is above
  error  -> tell them it could not be spoken; never claim it was
```
