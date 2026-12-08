/*
  Every word the chat shows lives in this file. Edit it, save, and reload the page.

  The page reads one global, window.CHAT_CONTENT, with these fields:

    title         Optional string. Page title and header. Default "HPG TERMINAL".
    sender        Optional string. Label on every message you send. Default "HPG RELAY".
    acceptLabel   Optional string. Text of the accept button. Default "ACCEPT".
    declineLabel  Optional string. Text of the decline button. Default "DECLINE".
    bootLines     Optional array of strings. On each visit one is picked at random and
                  shown under the ComStar logo while it boots, split either side of
                  the logo's tail at the space nearest the middle. Put a | where you
                  want the split instead, as in "WE OWN | YOU.". Add as many as you
                  like; leave it out, or use [], for the logo alone. The font has
                  capitals only and no digits.
    users         Required array with at least one entry, one per visitor:

      id          Required string, unique across users. Used as the dropdown value.
      name        Required string. Shown in the dropdown and as the visitor's label.
      intro       Required array of strings. Sent one by one after the animation.
      accept      Required array of strings. Sent after the visitor picks accept.
      decline     Required array of strings. Sent after the visitor picks decline.
      animation   Optional string. Default "uplink". Names an animation in the
                  ANIMATIONS registry in chat.js. To give a visitor a different
                  one, add it to that registry and set animation: "its-name" here.

  Messages are plain text, never HTML. Write \n inside a string for a line break.
  intro, accept and decline may be empty arrays ([]). Unknown fields are ignored.
  If anything is wrong, the page shows an error screen naming the field to fix.

  Everything in this file is public once the page is deployed.
*/
window.CHAT_CONTENT = {
  title: "HPG TERMINAL",
  sender: "HPG RELAY",
  acceptLabel: "ACCEPT",
  declineLabel: "DECLINE",
  bootLines: [
    "Comcast ain't got nothing on us!",
    "Courtesy of your friendly neighborhood telecom company.",
    "We own you.",
    "Don't forget to pay your phone bill.",
    "Redde Creditori Tuo, Fucko",
  ],
  users: [
    {
      id: "placeholder-one",
      name: "Placeholder Pilot",
      intro: [
        "[PLACEHOLDER] Priority traffic for you, MechWarrior. It crossed three HPG stations to reach this terminal.",
        "[PLACEHOLDER] Replace these lines in site/content.js with your own message.\nLine breaks like this one are kept.",
        "[PLACEHOLDER] Ask your question here. Will you answer the call?",
      ],
      accept: [
        "[PLACEHOLDER] Reply received. Write what happens after an accept here.",
        "[PLACEHOLDER] A second follow-up line, if you want one.",
      ],
      decline: [
        "[PLACEHOLDER] Understood. Write what happens after a decline here.",
      ],
    },
    {
      id: "placeholder-two",
      name: "Placeholder Commander",
      animation: "uplink",
      intro: [
        "[PLACEHOLDER] Commander, a sealed packet arrived for you from across the Inner Sphere.",
        "[PLACEHOLDER] This visitor sets animation: \"uplink\" to show how an animation is assigned.\nPut your own text here.",
      ],
      accept: [
        "[PLACEHOLDER] Confirmed. Write the accept follow-up for this visitor here.",
      ],
      decline: [
        "[PLACEHOLDER] Standing down. Write the decline follow-up for this visitor here.",
      ],
    },
  ],
};
