/*
  Every word the chat shows lives in this file. Edit it, save, and reload the page.

  The page reads one global, window.CHAT_CONTENT, with these fields:

    title         Optional string. Page title and header. Default "HPG TERMINAL".
    sender        Optional string. Label on every message you send. Default "HPG RELAY".
    acceptLabel   Optional string. Text of the accept button. Default "ACCEPT".
    declineLabel  Optional string. Text of the decline button. Default "DECLINE".
    bootLines     Optional array of strings. On each visit one is picked at random and
                  shown centred under the ComStar logo while it boots. Add as many
                  as you like; leave it out, or use [], for the logo alone. The font
                  has capitals only and no digits.
    users         Required array with at least one entry, one per visitor:

      id          Required string, unique across users. Used as the dropdown value.
      name        Required string. Shown in the dropdown and as the visitor's label.
      intro       Required array of strings. Sent one by one after the animation.
      accept      Required array of strings. Sent after the visitor picks accept.
      decline     Required array of strings. Sent after the visitor picks decline.
      animation   Optional string. Default "uplink". Names an animation in the
                  ANIMATIONS registry in chat.js. To give a visitor a different
                  one, add it to that registry and set animation: "its-name" here.
      icon        Optional string. An image shown in a slot left of the chat log,
                  as a path inside site/, such as "icons/serpent-shield-crt.webp".
                  site/icons/ also holds "icons/dragon-crt.webp",
                  "icons/fist-sword-crt.webp", "icons/polar-bear-crt.webp",
                  "icons/red-wolf-crt.webp" and "icons/shadow-jaguar-crt.webp"; put
                  new images there too. Leave it out for no icon, and the log
                  takes the full width.
      transcribe  Optional true or false. Default false. When true, each of your
                  messages to this visitor arrives as scrambled Japanese, mostly
                  kanji, and is transcribed into English from the left, instead
                  of typing out.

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
    "Your friendly neighborhood telecom company.",
    "We own you.",
    "Don't forget to pay your phone bill.",
    "Redde Creditori Tuo, Fucko",
  ],
  users: [
    {
      id: "jed",
      name: "Commander Joboki",
      icon: "icons/serpent-shield-crt.webp",
      transcribe: false,
      intro: [
        "This is Major General Margrethe Minuit, speaking on behalf of the Free Rasalhague Republic.",
        "I will be brief here.",
        "We have received disturbing reports from the Periphery. All comm channels with the Oberon Confederation have been cut. This includes all of our known black market comms. I am sure even at your age, you can understand the concern that elicits in our military command.",
        "We need every KungsArmé regiment stationed on the Kurita and FedCom borders, nor do we wish to send our men into unknown dangers.",
        "Therefore, I have been authorized to send you and your mercs on an exploratory mission to the Confederation. Should you choose to accept, we are prepared to offer 5,000,000 C-bills and full salvage rights to any mechs you find in the field.",
        "Do you accept these terms?"
      ],
      accept: [
        "Good.",
        "You and your company are to make your way to the Outpost system, where you will be provided with additional intel by local KungsArmé officers.",
        "Your transit to the Gustrell system is scheduled for the 15th of March.",
        "Your payment will be held in trust until your return and will be released to you after a full debrief on Outpost.",
        "För våra barn; För frihet!"
      ],
      decline: [
        "Understood. No additional offers from the Republic will be forthcoming. I recommend you find your way out of Rasalhague space quickly, we have little patience for freeloaders.",
      ],
    },
    {
      id: "jared",
      name: "Commander Spectre",
      icon:"icons/fist-sword-crt.webp",
      animation:"uplink",
      intro: [
        "Moin Herr Spectre! Hauptmann Augstein here, though I suppose I should be calling myself 'Captain' now. Don't want the Fedsuns getting their knickers in a twist again.",
        "The wife and I missed you at the last Oktoberfest, it's never as fun when you're not here to compete in the jousts. You won't believe how much that Steiner lad pranced around calling himself the 'greatest pilot in the system' when he knows right well that he just won because you were off-world. The nerve! I have half a mind to dust off the old Thunderbolt and show him what for! Though I may not fit in the saddle after all these years, not that you'll ever hear me admit it to Kommandant Dietrich. The kids send their greetings, little Marsell keeps asking when you'll be back to teach him how [MESSAGE CONTINUES FOR 174 LINES. SCANNING FOR RELEVANT INFORMATION AS PER YOUR CUSTOM FILTER 'CHATTERBOX'.]",
        "... haven't heard from the Periphery in a few months, high command seems to be fretting about it ...",
        "... patrol the border worlds from Here to Torland, couple of months at each world ...",
        "... need you at Here in early March ...",
        "... I wired 10,000,000 C-Bills to your account ...",
        "... Case of 3026 Timbiqui Red when you get back ... ",
      ],
      accept: [
        "Wie schön! I knew I could count on you my friend, good luck in the sticks for the next few months!",
      ],
      decline: [
        "Das ist nicht dein Ernst! I already wired the money! This is not how you treat a friend, Herr Spectre! I'll have you court-martialed!",
      ],
    },
    {
      id: "luke",
      name: "Chu-i Luke",
      icon:"icons/dragon-crt.webp",
      animation:"uplink",
      transcribe: true,
      intro: [
        "Chu-i [NAME]. This is Tai-sa Niwa.",
        "The eyes of the Metsuke have been blinded in the Periphery. We cannot see core-ward, and this greatly displeases the Dragon.",
        "You will reinforce the Rasalhague border with your lance. Go to Constance. You will remain there as forward liason for our exploratory expeditions. Work with them to lift the veil we find ourselves wearing.",
        "Report to me once you arrive on Richmond. The Dragon will not tolerate failure."
      ],
      accept: [
        "You acquit yourself with honor, Chu-i [NAME]. The Dragon remembers his loyal servants, and rewards them well.",
      ],
      decline: [
        "You mistook this for a request. It was not one. You will report to Constance, or you will find yourself hidden from the stars for your remaining years.",
      ],
    },    {
      id: "someone",
      name: "Star Commander Steve Tsang",
      icon:"icons/polar-bear-crt.webp",
      animation:"uplink",
      intro: [
        "Star Commander Tsang! First, I must give congratulations on your successful Trial of Bloodright. The name of Tsang carries a great weight, be sure you manage to carry it.",
        "Your first chance to prove yourself comes soon. ilKhan Showers has decided to call for the first true wave of Operation REVIVAL!",
        "We are to begin preparations for the invasion of Constance. We have bid down to a single Binary, but I trust you and your Star will be more than enough to handle the threat ",
      ],
      accept: [
        "[PLACEHOLDER] Confirmed. Write the accept follow-up for this visitor here.",
      ],
      decline: [
        "[PLACEHOLDER] Standing down. Write the decline follow-up for this visitor here.",
      ],
    },
    {
      id: "clanner-2",
      name: "smoke jaguar",
      icon:"icons/shadow-jaguar-crt.webp",
      animation:"uplink",
      intro: [
        "This one will be neutral",
        "[PLACEHOLDER] This visitor sets animation: \"uplink\" to show how an animation is assigned.\nPut your own text here.",
      ],
      accept: [
        "[PLACEHOLDER] Confirmed. Write the accept follow-up for this visitor here.",
      ],
      decline: [
        "[PLACEHOLDER] Standing down. Write the decline follow-up for this visitor here.",
      ],
    },
    {
      id: "steve",
      name: "wolf",
      icon:"icons/red-wolf-crt.webp",
      animation:"uplink",
      intro: [
        "This one will be terse with wanting to succeed",
        "[PLACEHOLDER] This visitor sets animation: \"uplink\" to show how an animation is assigned.\nPut your own text here.",
      ],
      accept: [
        "[PLACEHOLDER] Confirmed. Write the accept follow-up for this visitor here.",
      ],
      decline: [
        "[PLACEHOLDER] Standing down. Write the decline follow-up for this visitor here.",
      ],
    },
    {
      id: "misc",
      name: "i hope I don't need you",
      icon:"icons/fist-sword-crt.webp",
      animation:"uplink",
      intro: [
        "Moin Herr Spectre!",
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
