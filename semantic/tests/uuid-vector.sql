-- RFC 9562 Appendix B.2, evaluated with PostgreSQL built-in functions only.
SELECT
    (substr(hash, 1, 8) || '-' || substr(hash, 9, 4) || '-8' ||
     substr(hash, 14, 3) || '-' ||
     substr('89ab', ((('x' || substr(hash, 17, 1))::bit(4)::integer & 3) + 1), 1) ||
     substr(hash, 18, 3) || '-' || substr(hash, 21, 12))
FROM (
    SELECT encode(sha256(
        decode('6ba7b8109dad11d180b400c04fd430c8', 'hex') ||
        convert_to('www.example.com', 'UTF8')
    ), 'hex') AS hash
) vector;
