def classify(n)
  case n
  when 0 then :zero
  when 1..9 then :small
  else :large
  end
end

i = 0
while i < 3
  i += 1
  next if i == 2
  puts classify(i)
end
x = i > 2 ? "big" : "small" unless i.nil?
