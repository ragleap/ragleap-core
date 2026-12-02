# Ad and social drafts

Short drafts for ads and social posts, and a simple content calendar. They are off by default.

This helps an operator get a first draft and see what to check. A draft is text for a person to read. Nothing is posted, stored or sent. There is no platform token and no spend.

## Switch it on

    AD_DRAFTS_ENABLED=true

Restart the app after you set it.

## Drafts

`POST /ad-drafts` with a brief (operator role or above):

- `platform`: x, linkedin, instagram, facebook or google_search.
- `offer`: what you are promoting (required, up to 300 characters).
- `facts`: up to 10 facts the draft may use, up to 200 characters each. The model is told to use only these and never to invent a price, number, date, award or guarantee.
- `audience`, `goal`, `language` (default English), `tone` (friendly, professional, playful, urgent or calm) and `variants` (1 to 3).

You get back the drafts, each with its length and a list of flags. Plain code makes the checks, and it never cuts or changes the text:

- too long for the platform, or too many hashtags;
- a number that is not in your facts (whole numbers; 1500 and 1,500 match);
- a claim word that needs proof, such as guaranteed, best, risk-free, cure, #1, 100%, money back or only today. A claim you wrote in your own facts is not flagged.

A flag means "check this". No flag does not mean the draft is true or allowed on the platform. The platform limits are a helper and can change, so check them before you post.

## Calendar

`POST /ad-drafts/calendar` with `items` (each with a platform and an id or label), `start_date` (like 2026-12-07), `weekdays` (mon to sun) and `time` (like 10:00). It puts the items on the posting days in the order given, one per day, for the next 120 days. Items that do not fit are returned as unscheduled. It uses no model, and the times are local to the business.

## Limits

- Up to 6000 characters per draft is read; up to 60 items per calendar.
- The drafts go to the language model you configured, like a chat message. With a local model they stay on the machine.
- A second look is useful for important campaigns: the review panel (see review-panel.md) can critique a draft.
- Not done yet: publishing through an official platform API after approval, platform tokens, and a hard daily spend cap. A spend cap and publishing need their own design and review before anything is posted.
