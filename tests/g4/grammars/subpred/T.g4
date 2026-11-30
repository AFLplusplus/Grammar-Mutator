grammar T;
s : ID (';' | {true}?) ID EOF ;
ID : [a-z]+ ;
WS : [ \t\r\n]+ -> skip ;
