# A class with a constructor, an attribute, and an operator method
class Point
  def initialize(x, y = 0)
    @x = x
    @y = y
  end

  def +(other)
    Point.new(@x + other.x, @y + other.y)
  end

  def to_s = "(#{@x}, #{@y})"
end

module Shapes
  ORIGIN = Point.new(0)
end
