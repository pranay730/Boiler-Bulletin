# Multimodal flyer review

[Back to project README](../README.md)

## Review a flyer in the event desk

Flyer autofill defaults to Cloudflare Workers AI (Llama 4 Scout).
Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in the server environment
and restart. Use an account-scoped Workers AI token with Read and Edit.
Without credentials, manual entry and duplicate checks still work.
Selecting a flyer in Manual entry, Edit event or Submit an event sends
it to the configured provider. Admins can also scan saved uploads.
Cloudflare receives an optimized scan copy of up to 768 pixels on the longest
edge when this reduces its size. The normalized upload remains available for
QR decoding, duplicate detection, and the event card.
Picture URLs are not fetched. Usage counts against the provider quota.
To switch explicitly to OpenAI set FLYER_PROVIDER=openai and OPENAI_API_KEY.
FLYER_MODEL defaults to gpt-4.1-mini for OpenAI only. No automatic fallback
is performed. Instagram extraction is configured separately.

Public AI requests are capped at five per IP per clock hour and 100 across
the current and previous 23 hours. Admin requests have separate limits of
50 per address per hour and 100 total over the same window. Transient failures
get one retry, which also counts toward those limits. Successful scans are
cached using the normalized flyer, provider and campus date. The next scan
removes cached entries older than 24 hours. Before launch verify proxy IP
handling and protect the database, which contains extracted event information.

The reader infers a missing year within 183 days and flags weekday conflicts.
It uses campus hours for common time ranges and checks a small local list of
Purdue building codes. Recurrence and extra dates are descriptive only.
Verify admission and other optional details against the original flyer.
QR decoding is local. Only recognized HTTPS registration hosts can prefill
the RSVP field. Links are never opened automatically.

The public form checks published events only. Admin review also compares
drafts and flags similar uploaded images, including previously rejected ones.
Matches are suggestions. Repeated identical student details are deduplicated.
Use the editor to reconcile duplicates before deciding which draft to publish.

Run `python -m unittest -v` from the project directory for isolated tests.
