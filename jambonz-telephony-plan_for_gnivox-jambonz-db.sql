USE jambones;

-- 1. Create a Root Service Provider
INSERT IGNORE INTO service_providers (service_provider_sid, name) 
VALUES ('11111111-1111-1111-1111-111111111111', 'Univox Provider');

-- 2. Create your Tenant Account
INSERT IGNORE INTO accounts (account_sid, name, service_provider_sid, sip_realm, webhook_secret) 
VALUES ('22222222-2222-2222-2222-222222222222', 'Univox Internal', '11111111-1111-1111-1111-111111111111', 'univox.local', 'wh_secret_univox');

-- 3. Define the Webhooks in the new normalized table
INSERT IGNORE INTO webhooks (webhook_sid, url, method) 
VALUES ('55555555-5555-5555-5555-555555555555', 'http://univox-api:8000/api/v1/jambonz/incoming', 'POST');

INSERT IGNORE INTO webhooks (webhook_sid, url, method) 
VALUES ('66666666-6666-6666-6666-666666666666', 'http://univox-api:8000/api/v1/jambonz/status', 'POST');

-- 4. Define the Application (Linking the Webhooks via Foreign Keys)
INSERT IGNORE INTO applications (application_sid, name, account_sid, call_hook_sid, call_status_hook_sid) 
VALUES (
  '33333333-3333-3333-3333-333333333333', 
  'Univox AI Router', 
  '22222222-2222-2222-2222-222222222222', 
  '55555555-5555-5555-5555-555555555555',
  '66666666-6666-6666-6666-666666666666'
);

-- 5. Create a Routing Rule
INSERT IGNORE INTO phone_numbers (phone_number_sid, number, account_sid, application_sid)
VALUES ('44444444-4444-4444-4444-444444444444', '1000', '22222222-2222-2222-2222-222222222222', '33333333-3333-3333-3333-333333333333');
