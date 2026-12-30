# Configure a business

1. Create an agent with its public business name, preferred language and purpose. For an outbound product introduction, add a separate line such as `Service: annual maintenance` in the agent description. Use a short name without offers or scripts.
2. Open **Business** on the agent. Choose the category and operating model independently. Fill in public contacts, hours, a concise service list and verified fees. Add one current offer with its last valid local day. Use the business time zone for expiry. The workspace time zone continues to govern bookings.
3. Complete relevant category fields. Keep sensitive details out of public facts. The fields describe available services and policies. They do not update calendars, authorize transfers, establish inventory or subscribe a contact to messages.
4. For physical locations, add up to 20 uniquely named branches. Supply a complete speakable address, including city, and optionally a landmark, hours, contact, access information and both coordinates. Open each Google Maps share link yourself to verify the pin. Validation checks URL format and host only. Online-only businesses omit all branches.
5. Choose an existing call objective and review the greeting and one-minute wallet estimate. Save the draft before navigating away. Review the Knowledge tab for documents, Persona for disclosure and tone, Voice for speed and pronunciation, and Tools for enabled actions.
6. Test prices, an expired offer and branch selection using fictional facts before publishing. A text simulation may use a different conversation path from live voice. Publish from Overview only after review. Create a new draft to change published facts.

## Implementation and limits

The existing workspace-scoped version update accepts `escalation_policy.business_profile`. Existing profiles are optional. Cloning copies the snapshot. No migration, geocoding or map request is required. Only public data belongs here. The profile is visible to workspace users with agent access.

Category-specific fields supplement the approved service and price text. Only supported question intents can read these facts directly. Keep expiring promotions in the offer field and remove expired statements from uploaded files separately. Multiple branches describe locations and services. Staff calendars, availability, automatic nearest-branch distance calculations, live stock, proactive map delivery and verification of uploaded claims require separate integrations. Direct requests can queue an approved map under the [messaging rules](WHATSAPP_SETUP.md). The saved greeting is a script preview. Outbound speech can vary by objective and provider.

## Add authorized contacts

In **Contacts**, add an individual or import a UTF-8 CSV with the header `full_name,phone`. Optional columns are `preferred_language` and `lead_source`. Use international numbers including the country prefix or Indian national numbers. Supported language codes are `en-IN`, `hi-IN`, `te-IN`, `hi-en-IN` and `te-en-IN`.

The import accepts up to 200 rows per upload and requires contact creation access and authorization to store the data. The web file limit is 100 KB. Invalid rows stop the import. Existing normalized numbers remain untouched. Imported contacts start with no consent and retain applicable suppression. Record actual consent separately. Removing or changing a lead label never overrides suppression.

Use **Profile** to review consent history and, with call viewing access, up to 20 recent records per activity type. Agent assignment and lead stages are team labels. They do not redirect traffic or trigger actions. Do not enter sensitive data in notes. Use **Suppress a number** to block contact. Search and filter the list before exporting. Web exports mask phone numbers, so they cannot be reimported as a source of phone numbers.
