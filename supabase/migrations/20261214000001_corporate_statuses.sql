-- =============================================================================
-- 011a Corporate travel: booking statuses for approvals (blueprint §8.3, §9.3).
-- New enum values must be committed before they are used, so they get their
-- own migration; 011b (corporate) uses them.
-- =============================================================================
alter type public.booking_status add value if not exists 'pending_approval' before 'pending_payment';
alter type public.booking_status add value if not exists 'approval_rejected' after 'pending_approval';
