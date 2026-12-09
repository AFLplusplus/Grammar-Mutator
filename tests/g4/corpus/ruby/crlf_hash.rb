h = { "a" => 1, b: 2, :c => [3, nil, true] }
h.each { |k, v| puts "#{k}=#{v}" }
keys, values = h.keys, h.values
