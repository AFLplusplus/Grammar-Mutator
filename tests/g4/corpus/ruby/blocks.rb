total = 0
[1, 2, 3].each do |n|
  total += n * 2
end
squares = (1..5).map { |n| n ** 2 }
evens = squares.select { |n| n % 2 == 0 }
add = ->(a, b) { a + b }
puts add.call(total, evens.size)
