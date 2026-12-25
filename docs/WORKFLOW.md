# Student submissions and editorial workflow

[Back to project README](../README.md)

## Student submissions and swipe review

Students can use **Submit an event** on the public portal to send event details,
an optional RSVP link, and an optional JPEG, PNG, WebP, or HEIC flyer up to 5 MB.
Uploads are re-encoded as WebP and stored with the event. Set `SECRET_KEY` to
enable submissions.

The curator signs in at `/admin`. **Review queue** includes student submissions,
imports, and manual drafts. **Requests inbox** shows only student submissions.
On a touchscreen, swipe right on an unreviewed card to approve or left to
reject. The same actions are available as buttons. **Skip** leaves the event
pending, and **Undo last decision** returns the most recently decided event to
the queue. **Published** lists events the curator can update or unpublish.
Uploaded flyers are visible only to the curator until the event is published.

For the launch batch, the curator reviews the event details and confirms free
admission before commissioning a flyer. Use the organizer's flyer when supplied.
For an approved listing without one, generate an unbranded flyer, preview it
with the verified event details, and select **Publish** once the flyer is ready.
**Approve event** keeps it private in the queue. Publishing requires a saved
flyer, and a curator must unpublish an event before removing its flyer.
Select **Generate flyer** on the approved event to create and attach one.
The button uses the existing Cloudflare Workers AI credentials for artwork.
The app renders the saved event details as text on top of the artwork.
If those details change, use **Regenerate flyer** for a generated flyer or
**Confirm flyer matches** after checking an uploaded flyer. You can also
replace the flyer directly in the review queue. **Publish** becomes available
when the current flyer is ready.
