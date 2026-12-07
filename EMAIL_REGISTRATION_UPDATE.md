# PEARL AI — Email Registration Update

## Change
- Removed the Gmail-only domain restriction from registration.
- Kept general email-format validation.
- Kept duplicate-email checking.
- Updated registration and login wording from Gmail to email address.
- College domains such as `sritcbe.ac.in` are accepted if the address has a valid email format.

## Validation
- Python syntax compilation: run during packaging.
- ZIP integrity: run during packaging.
- Live registration/email delivery: not tested.

## Note
Accepting an email domain at registration does not prove mailbox ownership. Add email verification if you need to confirm that the registrant controls the college mailbox.
