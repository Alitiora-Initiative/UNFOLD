CREATE TABLE observation (
  plot TEXT NOT NULL,
  species TEXT NOT NULL,
  count INTEGER NOT NULL CHECK (count >= 0)
);

SELECT species,
       COUNT(*) AS plots,
       SUM(count) AS total,
       MIN(count) AS least,
       MAX(count) AS most
FROM observation
GROUP BY species
ORDER BY species;
