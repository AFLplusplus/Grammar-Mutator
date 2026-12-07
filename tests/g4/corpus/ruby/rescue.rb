def risky(value)
  raise ArgumentError, "negative" if value < 0
  Math.sqrt(value)
rescue ArgumentError => e
  puts e.message
  nil
ensure
  $calls = ($calls || 0) + 1
end

begin
  risky(-1)
rescue StandardError
  retry if false
end
