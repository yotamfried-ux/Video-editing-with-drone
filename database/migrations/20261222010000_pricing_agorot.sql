-- pricing.price_ils is an integer number of agorot (the web API, Stripe and the app all read it that way), but the
-- first seed stored whole shekels: 79 was shown and charged as 0.79 ILS. Stripe refuses charges under 2 ILS (200), so
-- a stored value below 200 can only be a shekel amount. Running this twice changes nothing.
update public.pricing set price_ils = price_ils * 100, updated_at = now() where price_ils > 0 and price_ils < 200;
