grammar T;
prog : line+ ;
line : ID (NL | EOF) ;
ID : [a-z]+ ;
NL : [\n] ;
WS : [ \t]+ -> skip ;
